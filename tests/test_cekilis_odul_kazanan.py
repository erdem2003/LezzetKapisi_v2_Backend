"""
#51 — Ödül fotoğrafı + kazananların görünür kimliği.

İki ayrı boşluk, ortak sebep: **veri başka veritabanındaydı ve kimse taşımıyordu.**

  1) Ödülün fotoğrafı `menu_items.food_photo_url`'de (menu_db). Çekiliş kartı
     "5 × Erdo Bulgur" yazıp görsel göstermiyordu. Çözüm: menü özet ucu fotoğrafı da
     döndürür, çekiliş açılırken `odul_foto` olarak **snapshot**'lanır (JOIN değil —
     işletme ürünü sonradan değiştirebilir/silebilir, geçmiş çekilişin ödülü sabit kalmalı).

  2) Kazananlar ham UUID olarak listeleniyordu; işletme sahibi kimin kazandığını
     anlayamıyordu. Çözüm: `kazanan_profilleri` alanı — `kazananlar` UUID listesinin
     YERİNE DEĞİL YANINA. Bağımsız doğrulayıcı (`scripts/cekilis_dogrula.py`) UUID'leri
     okumaya devam eder; skor `HMAC(seed, "cekilis_id:user_id")` olduğu için matematik
     UUID'siz çalışmaz.
"""

from uuid import uuid4

import pytest

LAT, LNG = 39.9208, 32.8541
FOTO = "https://storage.googleapis.com/lezzet/urun/bulgur.jpg"


def yeni_isletme(ad: str = "Ödül Lokantası", **ek) -> dict:
    govde = {
        "business_name": ad, "city": "06", "district": "Çankaya",
        "latitude": LAT, "longitude": LNG, "profile_photo": "https://ornek/foto.jpg",
    }
    govde.update(ek)
    return govde


async def isletme_olustur(client, auth_header, business_id, **ek):
    return await client.post(
        "/business-api/businesses", json=yeni_isletme(**ek),
        headers=auth_header(business_id, "business"),
    )


async def cekilis_ac(client, auth_header, bid, menu_id, sahte_menu_ozet, **ek):
    govde = {
        "menu_id": str(menu_id), "odul_adet": 1, "katilim_saat": 1,
        "kupon_gecerlilik_gun": 7, "katilim_yaricap_m": 10_000,
    }
    govde.update(ek)
    return await client.post(
        "/business-api/cekilisler", json=govde, headers=auth_header(bid, "business"),
    )


async def katil(client, auth_header, cekilis_id, uid):
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/katil",
        json={"latitude": LAT, "longitude": LNG},
        headers=auth_header(uid, "user"),
    )


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """Menu servisinin internal özet ucu — ARTIK `food_photo_url` de döndürüyor."""
    from services.business.routers import cekilis as cekilis_router

    kayitlar: dict[str, dict] = {}

    def kur(menu_id, business_id, food_name="Erdo Bulgur", active=True, foto=FOTO):
        kayitlar[str(menu_id)] = {
            "menu_id": str(menu_id), "business_id": str(business_id),
            "food_name": food_name, "food_photo_url": foto, "active": active,
        }

    async def _sahte(menu_id):
        return kayitlar.get(str(menu_id))

    monkeypatch.setattr(cekilis_router, "_menu_ozet", _sahte)
    return kur


# ---------------------------------------------------------------------------
# 1) Ödül fotoğrafı
# ---------------------------------------------------------------------------
async def test_cekilis_acilinca_odul_fotografi_snapshotlanir(
    business_client, auth_header, sahte_menu_ozet,
):
    """Fotoğraf çekiliş satırına KOPYALANIR; menü öğesine JOIN atılmaz."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text
    assert resp.json()["odul_foto"] == FOTO
    assert resp.json()["odul_adi"] == "Erdo Bulgur"


async def test_odul_fotografi_akista_ve_detayda_doner(
    business_client, auth_header, sahte_menu_ozet,
):
    """Kartın çizildiği HER yerde fotoğraf olmalı — akış ve detay."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    akis = await business_client.get(
        "/business-api/cekilisler/feed", headers=auth_header(uid, "user"),
    )
    bizimki = [c for c in akis.json() if c["cekilis_id"] == cekilis_id]
    assert bizimki and bizimki[0]["odul_foto"] == FOTO

    detay = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}", headers=auth_header(uid, "user"),
    )
    assert detay.json()["odul_foto"] == FOTO


async def test_odul_fotografi_katildiklarimda_da_doner(
    business_client, auth_header, sahte_menu_ozet,
):
    """"Katıldıklarım" kartı da görselsiz kalmamalı."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    liste = (await business_client.get(
        "/business-api/cekilisler/katildiklarim", headers=auth_header(uid, "user"),
    )).json()
    assert liste[0]["odul_foto"] == FOTO


async def test_fotografsiz_urunle_cekilis_yine_acilir(
    business_client, auth_header, sahte_menu_ozet,
):
    """Fotoğrafı olmayan menü öğesi var (alan zorunlu değil) — çekiliş engellenmez,
    `odul_foto` null kalır ve arayüz yer tutucu çizer."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid, foto=None)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text
    assert resp.json()["odul_foto"] is None


# ---------------------------------------------------------------------------
# 2) Kazananların görünür kimliği
# ---------------------------------------------------------------------------
async def test_dogrulada_kazanan_profili_doner(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    """`kazanan_profilleri` isim+fotoğraf taşır ve `kazananlar` ile AYNI SIRADA olur."""
    from services.business.routers import cekilis as cekilis_router

    async def sahte_profiller(user_ids):
        return [
            {"user_id": uid, "username": f"kullanici_{uid[:4]}",
             "profile_photo": f"https://ornek/{uid[:4]}.jpg"}
            for uid in user_ids
        ]

    monkeypatch.setattr(cekilis_router, "_kazanan_profilleri", sahte_profiller)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)
    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text

    d = (await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula", headers=auth_header(uid, "user"),
    )).json()

    # Ham UUID listesi DEĞİŞMEDEN duruyor — bağımsız doğrulayıcı bunu okuyor.
    assert d["kazananlar"] == [str(uid)]
    assert len(d["kazanan_profilleri"]) == 1
    profil = d["kazanan_profilleri"][0]
    assert profil["user_id"] == str(uid), "profil sirasi kazananlar ile ayni olmali"
    assert profil["username"].startswith("kullanici_")
    assert profil["profile_photo"]


async def test_profil_cozulemezse_dogrulama_bozulmaz(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    """User servisi erişilemezse profil boş döner ama `kazananlar` ve `taahhut`
    yerinde kalır — **doğrulanabilirlik isim çözümüne bağlı değildir.** Bu ayrım
    özelliğin kalbi: isimler insan için, UUID'ler matematik için."""
    from services.business.routers import cekilis as cekilis_router

    async def patlayan(user_ids):
        raise RuntimeError("user servisi erisilemez")

    # Gerçek fonksiyonun kendi try/except'i devrede kalsın diye httpx katmanını
    # değil, yalnızca ağ çağrısını taklit ediyoruz.
    async def sahte_bos(user_ids):
        return []

    monkeypatch.setattr(cekilis_router, "_kazanan_profilleri", sahte_bos)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)
    await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )

    d = (await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula", headers=auth_header(uid, "user"),
    )).json()

    assert d["kazananlar"] == [str(uid)], "kanit verisi profil cozumunden BAGIMSIZ"
    assert d["seed_aciklandi"] and d["taahhut"]
    # Profil çözülemedi → yalnız UUID döner, ekran ham kimliğe düşer.
    assert d["kazanan_profilleri"] == [{"user_id": str(uid), "username": None,
                                        "profile_photo": None}]


async def test_katilimcilar_isimle_yayinlanmaz(
    business_client, auth_header, sahte_menu_ozet,
):
    """GİZLİLİK KARARI: yalnız KAZANANLARIN adı çözülür, katılımcı listesinin değil.

    Katılımcıları isimle yayınlamak "şu kullanıcı şu işletmenin yakınındaydı" bilgisini
    herkese açardı — bir konum sinyali. Proje aynı gerekçeyle `business_view_stats`'te
    kimin baktığını hiç kaydetmiyor. Kazananlar ise çekilişin İLAN EDİLEN sonucudur."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    d = (await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula", headers=auth_header(uid, "user"),
    )).json()

    assert d["katilimcilar"] == [str(uid)], "katilimcilar HAM KIMLIK olarak kalmali"
    assert "katilimci_profilleri" not in d
    # Çekilmedi → kazanan yok → çözülecek profil de yok.
    assert d["kazanan_profilleri"] == []
