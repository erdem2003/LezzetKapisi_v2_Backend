"""
Faz 3 — #7 (yorumda fotoğraf) · #22 (yorum düzenleme) · #34 · #10 (istatistik + rozet).

Sınanan bitti sayılma ölçütleri:
  #7  → fotoğraf URL'leri yorumla birlikte dönüyor; 3'ten fazlası reddediliyor
  #22 → yalnız yazarı düzenleyebiliyor; düzenlenince `edited_at` doluyor ve
        `classified` SIFIRLANIYOR (etiketler eski metne göre kalmasın)
  #34 → istatistik iki servisten toplanıyor; biri düşse bile uç ÇALIŞIYOR
  #10 → rozetler sayaçtan türetiliyor; kazanılmayanlar da ilerlemesiyle dönüyor
"""

from uuid import uuid4

import pytest

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(**ek) -> dict:
    g = {"business_name": "Faz3 Test", "city": "06", "latitude": LAT,
         "longitude": LNG, "profile_photo": "https://o/f.jpg"}
    g.update(ek)
    return g


async def isletme_ac(client, auth_header, bid):
    return await client.post("/business-api/businesses", json=yeni_isletme(),
                             headers=auth_header(bid, "business"))


# ---------------------------------------------------------------------------
# #7 — Yorumda fotoğraf
# ---------------------------------------------------------------------------
async def test_yorumda_fotograf_kaydediliyor(business_client, auth_header):
    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Sunum çok güzeldi.",
              "photo_urls": ["https://gcs/1.jpg", "https://gcs/2.jpg"]},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["photo_urls"] == ["https://gcs/1.jpg", "https://gcs/2.jpg"]


async def test_uc_fotograftan_fazlasi_reddedilir(business_client, auth_header):
    """Sınır ŞEMADA ve DB'de (CHECK) — istemciye güvenilmez."""
    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Çok fotoğraf", "photo_urls": [f"https://g/{i}.jpg" for i in range(4)]},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 422


async def test_fotografsiz_yorum_bos_liste_doner(business_client, auth_header):
    """Eski istemciler kırılmamalı: alan gönderilmezse boş liste."""
    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json={"comment": "Fotoğrafsız."},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 201
    assert r.json()["photo_urls"] == []


# ---------------------------------------------------------------------------
# #22 — Yorum düzenleme
# ---------------------------------------------------------------------------
async def test_yorum_duzenlenince_iz_kaliyor(business_client, auth_header):
    """Şeffaflık: "düzenlendi" etiketi olmadan, işletme cevap verdikten sonra
    yorumun değiştirilmesi fark edilmezdi."""
    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json={"comment": "İlk hâli."},
        headers=auth_header(uid, "user"),
    )
    cid = ilk.json()["comment_id"]
    assert ilk.json()["edited_at"] is None

    r = await business_client.patch(
        f"/business-api/comments/{cid}", json={"comment": "Düzeltilmiş hâli."},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["comment"] == "Düzeltilmiş hâli."
    assert r.json()["edited_at"] is not None


async def test_duzenleme_etiketleri_sifirlar(business_client, auth_header):
    """Metin değişti → eski etiketler YANLIŞ. classified=false olmalı ki NLP Worker
    yeniden sınıflandırsın (#42 mutabakat taraması da bunu yakalar)."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json={"comment": "Hijyen kötüydü."},
        headers=auth_header(uid, "user"),
    )
    cid = ilk.json()["comment_id"]

    # NLP Worker işlemiş gibi davran
    await db.get_pool().execute(
        """UPDATE business_comments SET classified = true, labels = ARRAY[1,0,0,0,0,0,0,0]
            WHERE comment_id = $1""", cid,
    )
    await business_client.patch(
        f"/business-api/comments/{cid}", json={"comment": "Aslında hijyen iyiydi, düzeltiyorum."},
        headers=auth_header(uid, "user"),
    )
    satir = await db.get_pool().fetchrow(
        "SELECT classified, labels FROM business_comments WHERE comment_id = $1", cid,
    )
    assert satir["classified"] is False, "etiketler eski metne göre kalmış"
    assert satir["labels"] is None


async def test_baskasinin_yorumu_duzenlenemez(business_client, auth_header):
    """Sahiplik SQL'de (`WHERE sender_id`): önce oku-sonra yaz yerine tek sorgu."""
    bid, a, b = uuid4(), uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json={"comment": "A'nın yorumu."},
        headers=auth_header(a, "user"),
    )
    cid = ilk.json()["comment_id"]
    r = await business_client.patch(
        f"/business-api/comments/{cid}", json={"comment": "B ele geçirdi."},
        headers=auth_header(b, "user"),
    )
    assert r.status_code == 404


async def test_duzenlemede_fotograf_korunur_ve_silinebilir(business_client, auth_header):
    """None = dokunma, [] = sil. İki farklı niyet, ikisi de ifade edilebilmeli."""
    bid, uid = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Fotoğraflı.", "photo_urls": ["https://g/1.jpg"]},
        headers=auth_header(uid, "user"),
    )
    cid = ilk.json()["comment_id"]

    # photo_urls YOK → korunmalı
    r = await business_client.patch(
        f"/business-api/comments/{cid}", json={"comment": "Metni değiştirdim."},
        headers=auth_header(uid, "user"),
    )
    assert r.json()["photo_urls"] == ["https://g/1.jpg"]

    # boş liste → silinmeli
    r = await business_client.patch(
        f"/business-api/comments/{cid}",
        json={"comment": "Fotoğrafı kaldırdım.", "photo_urls": []},
        headers=auth_header(uid, "user"),
    )
    assert r.json()["photo_urls"] == []


async def test_menu_yorumu_da_duzenlenebilir(menu_client, auth_header):
    """İki serviste aynı sözleşme — mobil tek bileşen kullanabilsin."""
    bid, uid = uuid4(), uuid4()
    urun = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Lahmacun", "food_description": "t", "food_price": 90.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    mid = urun.json()["menu_id"]
    ilk = await menu_client.post(
        f"/menu-api/menu/{mid}/comment", json={"comment": "İlk."},
        headers=auth_header(uid, "user"),
    )
    cid = ilk.json()["comment_id"]
    r = await menu_client.patch(
        f"/menu-api/comments/{cid}", json={"comment": "Düzeltilmiş."},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 200, r.text
    assert r.json()["edited_at"] is not None


# ---------------------------------------------------------------------------
# #34 · #10 — İstatistik ve rozetler
# ---------------------------------------------------------------------------
def test_rozetler_sayactan_turetiliyor():
    """Tablo YOK: rozet, sayaçların bir yorumu. Eşik değişince geçmiş de düzelir."""
    from services.user import rozetler

    r = rozetler.hesapla({"toplam_yorum": 12, "toplam_oy": 3, "farkli_ilce": 1,
                          "dogrulanmis_oy": 0, "fotografli_yorum": 0})
    kodlar = {x.kod: x for x in r}
    assert kodlar["gurme"].kazanildi is True, "12 yorum → Gurme kazanılmalı"
    assert kodlar["kasif"].kazanildi is False


def test_kazanilmayan_rozet_de_ilerlemesiyle_doner():
    """"3 yorum daha yaz, Gurme ol" bir hedef; yalnız kazanılanları göstermek
    rozeti ödül olmaktan çıkarıp süse çevirirdi."""
    from services.user import rozetler

    r = rozetler.hesapla({"toplam_yorum": 7, "toplam_oy": 0, "farkli_ilce": 0,
                          "dogrulanmis_oy": 0, "fotografli_yorum": 0})
    gurme = next(x for x in r if x.kod == "gurme")
    assert gurme.kazanildi is False
    assert (gurme.ilerleme, gurme.hedef) == (7, 10)


def test_ilerleme_hedefi_asmaz():
    """100 yorum yazan biri "100/10" görmemeli — ilerleme çubuğu taşardı."""
    from services.user import rozetler

    r = rozetler.hesapla({"toplam_yorum": 100, "toplam_oy": 0, "farkli_ilce": 0,
                          "dogrulanmis_oy": 0, "fotografli_yorum": 0})
    gurme = next(x for x in r if x.kod == "gurme")
    assert gurme.ilerleme == gurme.hedef == 10


def test_seviye_toplam_katkidan_hesaplanir():
    from services.user import rozetler

    assert rozetler.seviye({"toplam_yorum": 0, "toplam_oy": 0})[1] == "Yeni"
    assert rozetler.seviye({"toplam_yorum": 30, "toplam_oy": 30})[1] == "Düzenli"
    assert rozetler.seviye({"toplam_yorum": 300, "toplam_oy": 200})[1] == "Usta"


async def test_istatistik_servis_dusukken_de_calisir(user_client, auth_header, monkeypatch):
    """FAIL-SOFT: sayaç servisi düşse bile profil ekranı KARARMAMALI.

    503 dönmek daha "doğru" görünürdü ama kullanıcı "verilerim silindi mi?" diye
    paniklerdi. Eksik kaynak açıkça bildiriliyor."""
    import httpx as _httpx

    class Patlayan:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, *a, **k): raise _httpx.ConnectError("servis yok")

    monkeypatch.setattr("services.user.routers.users.httpx.AsyncClient", Patlayan)

    r = await user_client.get("/user-api/users/me/stats", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200, "sayaç servisi düşünce profil de çöktü"
    d = r.json()
    assert d["toplam_yorum"] == 0
    assert set(d["eksik_kaynak"]) == {"business", "menu"}, "eksik kaynak bildirilmedi"
    assert d["rozetler"], "rozetler yine de hesaplanmalı"


async def test_menu_aktivitesi_kategori_dondurur(menu_client, auth_header):
    """#34 — "en çok puan verdiğin kategori" gerçekten hesaplanabiliyor mu.

    ⚠️ BU TEST SONRADAN EKLENDİ: ilk yazımda `food_categories` kolonları yanlış
    isimle sorgulanmıştı (`category_id`/`name` yerine `food_id`/`food_name`) ve
    500 dönüyordu. Fonksiyonel testler bunu görmedi çünkü menü aktivitesi hiç
    çağrılmıyordu — yalnızca canlı doğrulamada ortaya çıktı.
    """
    from services.menu import db
    from services.menu.repository import menu_repo

    bid, uid = uuid4(), uuid4()
    urun = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "İskender", "food_description": "t", "food_price": 250.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    mid = urun.json()["menu_id"]
    await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": 5},
                           headers=auth_header(uid, "user"))

    sonuc = await menu_repo.user_activity(db.get_pool(), uid)
    assert sonuc["oy"] == 1
    assert sonuc["ortalama_verilen_puan"] == 5.0
    # Kategori adı çözülebilmeli (kolon adları doğru olmalı)
    assert sonuc["en_cok_puanlanan_kategori"] is not None
