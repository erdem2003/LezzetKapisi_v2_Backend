"""
#51 — "Katıldıklarım" ucu + kaybedene sonuç bildirimi.

**Kapatılan boşluk:** çekilen çekiliş `feed`ten düşüyordu (`durum='katilima_acik'`
filtresi) ve kullanıcının katıldığına dair hiçbir iz kalmıyordu. Kazanan kuponunu
"Kuponlarım"da görüyordu; **kaybeden hiçbir şey göremiyordu** — sonucu da, adalet
kanıtını da. Bu, projenin farklılaştığı iddianın (kanıtlanabilir adalet) tam da
kanıta en çok ihtiyaç duyan kişiye ulaşmaması demekti.

Bu dosya iki şeyi sınar:
  1) `GET /cekilisler/katildiklarim` — katılınan çekilişler, KAZANAN ve KAYBEDEN için
     ayrı ayrı; çekiliş yapıldıktan sonra da erişilebilir; kanıt alanlarını taşır.
  2) Çekiliş anında KATILAN HERKESE bildirim gider (kazanana `_KAZANDIN`,
     kazanamayana `_SONUC`) — ikisi ayrı tür.
"""

from uuid import uuid4

import pytest

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "Katıldıklarım Lokantası", **ek) -> dict:
    govde = {
        "business_name": ad,
        "city": "06",
        "district": "Çankaya",
        "latitude": LAT,
        "longitude": LNG,
        "profile_photo": "https://ornek/foto.jpg",
    }
    govde.update(ek)
    return govde


async def isletme_olustur(client, auth_header, business_id, **ek):
    return await client.post(
        "/business-api/businesses", json=yeni_isletme(**ek),
        headers=auth_header(business_id, "business"),
    )


async def cekilis_ac(client, auth_header, bid, menu_id, sahte_menu_ozet, **ek):
    sahte_menu_ozet(menu_id, bid)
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


async def katildiklarim(client, auth_header, uid):
    return await client.get(
        "/business-api/cekilisler/katildiklarim", headers=auth_header(uid, "user"),
    )


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    from services.business.routers import cekilis as cekilis_router

    kayitlar: dict[str, dict] = {}

    def kur(menu_id, business_id, food_name="Fıstıklı Kek", active=True):
        kayitlar[str(menu_id)] = {
            "menu_id": str(menu_id), "business_id": str(business_id),
            "food_name": food_name, "active": active,
        }

    async def _sahte(menu_id):
        return kayitlar.get(str(menu_id))

    monkeypatch.setattr(cekilis_router, "_menu_ozet", _sahte)
    return kur


# ---------------------------------------------------------------------------
# 1) Katıldıklarım ucu
# ---------------------------------------------------------------------------
async def test_katilmadan_once_liste_bos(business_client, auth_header):
    """Hiç katılmamış kullanıcı boş liste alır — 404 değil."""
    resp = await katildiklarim(business_client, auth_header, uuid4())
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


async def test_katilinca_listede_gorunur(
    business_client, auth_header, sahte_menu_ozet,
):
    """Katılım sonrası çekiliş listede; henüz çekilmediği için `kazandi` False ve
    `durum` hâlâ 'katilima_acik' — ekran bunu "kaybettin" değil "bekliyor" gösterecek."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    assert (await katil(business_client, auth_header, cekilis_id, uid)).status_code == 200

    resp = await katildiklarim(business_client, auth_header, uid)
    assert resp.status_code == 200, resp.text
    liste = resp.json()
    assert len(liste) == 1
    kayit = liste[0]
    assert kayit["cekilis_id"] == cekilis_id
    assert kayit["durum"] == "katilima_acik"
    assert kayit["kazandi"] is False
    assert kayit["kupon_id"] is None
    assert kayit["business_name"] == "Katıldıklarım Lokantası"
    assert kayit["odul_adi"] == "Fıstıklı Kek"
    # Kanıta giden alanlar — bu ucun asıl varlık sebebi.
    assert kayit["taahhut"]
    assert kayit["seed_aciklandi"] is None      # henüz çekilmedi


async def test_kaybeden_cekilisten_sonra_da_gorur_ve_kanita_ulasir(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
):
    """BU DOSYANIN ASIL TESTİ.

    İki kişi katılır, ödül 1 — biri kaybeder. Çekiliş yapıldıktan sonra kaybeden
    kullanıcı çekilişi HÂLÂ görebilmeli (feed'te göremez, orası `katilima_acik`
    filtreli) ve `seed_aciklandi` ile doğrulama ekranına gidebilmeli."""
    bid, menu_id = uuid4(), uuid4()
    uid1, uid2 = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, odul_adet=1,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid1)
    await katil(business_client, auth_header, cekilis_id, uid2)

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text
    kazananlar = cek.json()["kazananlar"]
    assert len(kazananlar) == 1
    kaybeden = str(uid2) if kazananlar[0] == str(uid1) else str(uid1)
    kazanan = kazananlar[0]

    # Çekiliş akıştan düştü mü? (kaybedenin onu orada bulamayacağının kanıtı)
    akis = await business_client.get(
        "/business-api/cekilisler/feed", headers=auth_header(kaybeden, "user"),
    )
    assert all(c["cekilis_id"] != cekilis_id for c in akis.json()), \
        "cekilen cekilis feed'te kalmamali"

    # ...ama Katıldıklarım'da DURUYOR.
    resp = await katildiklarim(business_client, auth_header, kaybeden)
    assert resp.status_code == 200, resp.text
    liste = resp.json()
    assert len(liste) == 1
    kayit = liste[0]
    assert kayit["durum"] == "cekildi"
    assert kayit["kazandi"] is False, "kaybeden kazanmis gorunmemeli"
    assert kayit["kupon_id"] is None
    # Kanıt erişilebilir: tohum açıklandı, taahhütle karşılaştırılabilir.
    assert kayit["seed_aciklandi"] is not None, \
        "kaybeden adalet kanitina ulasabilmeli - bu ucun varlik sebebi"
    assert kayit["taahhut"]

    # Kazanan tarafında aynı uç kuponu gösterir.
    kz = await katildiklarim(business_client, auth_header, kazanan)
    kayit_k = kz.json()[0]
    assert kayit_k["kazandi"] is True
    assert kayit_k["kupon_id"] is not None
    assert kayit_k["kupon_durum"] == "olusturuldu"

    # Kanıt satırının parçası: kaç kişiyle yarıştığı. Bu sayı olmadan "adil seçildin"
    # cümlesi soyut kalıyor — iki katılımcı vardı, ikisi de bunu görebilmeli.
    assert kayit["katilimci_sayisi"] == 2
    assert kayit_k["katilimci_sayisi"] == 2


async def test_baskasinin_katilimi_gorunmez(
    business_client, auth_header, sahte_menu_ozet,
):
    """Liste `user_id` ile filtreleniyor — başkasının katıldığı çekiliş sızmaz."""
    bid, menu_id, uid, yabanci = uuid4(), uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    resp = await katildiklarim(business_client, auth_header, yabanci)
    assert resp.status_code == 200
    assert resp.json() == []


async def test_iptal_edilen_cekilis_gerekcesiyle_gorunur(
    business_client, auth_header, sahte_menu_ozet,
):
    """İptal edilen çekiliş listeden KAYBOLMAZ; gerekçesiyle görünür — kullanıcı
    katıldığı şeye ne olduğunu öğrenebilmeli."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    iptal = await business_client.post(
        f"/business-api/cekilisler/{cekilis_id}/iptal",
        json={"sebep": "Ürün tükendi"}, headers=auth_header(bid, "business"),
    )
    assert iptal.status_code == 200, iptal.text

    kayit = (await katildiklarim(business_client, auth_header, uid)).json()[0]
    assert kayit["durum"] == "iptal"
    assert kayit["iptal_sebebi"] == "Ürün tükendi"
    assert kayit["kazandi"] is False


async def test_rota_sirasi_katildiklarim_uuid_sanilmaz(business_client, auth_header):
    """`/cekilisler/katildiklarim`, `/cekilisler/{cekilis_id}`ten ÖNCE tanımlı olmalı.
    Sonra tanımlansaydı "katildiklarim" bir UUID sanılır ve 422 dönerdi — bu depoda
    daha önce yaşanmış bir tuzağın regresyon freni."""
    resp = await katildiklarim(business_client, auth_header, uuid4())
    assert resp.status_code == 200, \
        f"rota sirasi bozulmus olabilir (422 = UUID sanildi): {resp.status_code}"


# ---------------------------------------------------------------------------
# 2) Sonuç bildirimi — KATILAN HERKESE
# ---------------------------------------------------------------------------
async def test_cekiliste_kaybedene_de_bildirim_gider(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    """Kazanan `_KAZANDIN`, kazanamayan `_SONUC` alır. İkisi AYRI tür: kaybedene
    "Kazandın!" göndermek yanlış olurdu, hiç göndermemek ise onu sonuçtan habersiz
    bırakıyordu."""
    from shared import event_bus as eb

    yayinlar: list[dict] = []

    async def sahte_publish(stream, fields, **kwargs):
        yayinlar.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte_publish)

    bid, menu_id = uuid4(), uuid4()
    uid1, uid2, uid3 = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, odul_adet=1,
    )).json()["cekilis_id"]
    for uid in (uid1, uid2, uid3):
        await katil(business_client, auth_header, cekilis_id, uid)

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text
    kazananlar = set(cek.json()["kazananlar"])

    kazandin = [f for f in yayinlar if f.get("type") == eb.EVENT_PUSH_CEKILIS_KAZANDIN]
    sonuc = [f for f in yayinlar if f.get("type") == eb.EVENT_PUSH_CEKILIS_SONUC]

    assert len(kazandin) == 1
    assert kazandin[0]["recipient_id"] in kazananlar

    # Kalan iki katılımcı sonuç bildirimi almalı — hiçbiri atlanmamalı.
    assert len(sonuc) == 2, "kazanamayan HER katilimciya sonuc bildirimi gitmeli"
    sonuc_alanlar = {f["recipient_id"] for f in sonuc}
    assert sonuc_alanlar == {str(uid1), str(uid2), str(uid3)} - kazananlar
    # Kazanan İKİ bildirim birden almamalı.
    assert not (sonuc_alanlar & kazananlar), "kazanan sonuc bildirimi de almamali"
    # Bildirim çekilişe götürmeli (mobil doğrulama ekranını açacak).
    assert sonuc[0]["cekilis_id"] == cekilis_id


async def test_katilimcisiz_cekiliste_sonuc_bildirimi_yayinlanmaz(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    """Kimse katılmadıysa çekiliş iptal edilir; gönderilecek sonuç da yoktur."""
    from shared import event_bus as eb

    yayinlar: list[dict] = []

    async def sahte_publish(stream, fields, **kwargs):
        yayinlar.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte_publish)

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200
    assert cek.json()["durum"] == "iptal"

    from shared import event_bus as eb2
    assert not [f for f in yayinlar if f.get("type") == eb2.EVENT_PUSH_CEKILIS_SONUC]
