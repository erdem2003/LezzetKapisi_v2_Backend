"""
#51 — İşletme Çekilişi: kupon kullanımı ve MANİPÜLASYON KORUMASI (hafiza/cekilis.md §4, §7).

Bu dosyanın en kritik testi `test_promosyon_ziyaretinin_yildizi_ortalamayi_etkilemez`:
kazanan kuponunu kullanıp check-in açtıktan sonra 5 yıldız verse bile, işletmenin
`average_star` VE `average_star_verified`'ı DEĞİŞMEMELİ. Bu, bu özelliğin var olma
şartıdır — bedava ürünle puan SATIN ALINAMAZ (cekilis.md §4.2).
"""

import hashlib
from uuid import UUID, uuid4

import pytest

from shared import qr_sign

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "Çekilişçi Lokanta", **ek) -> dict:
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
        "/business-api/businesses",
        json=yeni_isletme(**ek),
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


async def katil(client, auth_header, cekilis_id, uid, *, lat=LAT, lng=LNG, **ek):
    govde = {"latitude": lat, "longitude": lng}
    govde.update(ek)
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/katil", json=govde,
        headers=auth_header(uid, "user"),
    )


async def cekilis_ac_ve_kazandir(
    client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet, **ek,
) -> "tuple[str, str]":
    """Çekiliş açar, TEK katılımcıyı katılımdan kazanana kadar götürür.

    Tek katılımcıyla determinizm zaten test_cekilis_katilim.py'de sınandı; burada
    amaç kupon akışı için kazanan bir kullanıcı ELDE ETMEK. Döner: (cekilis_id, kazanan_uid)."""
    cekilis_id = (await cekilis_ac(client, auth_header, bid, menu_id, sahte_menu_ozet, **ek)).json()["cekilis_id"]
    uid = uuid4()
    r = await katil(client, auth_header, cekilis_id, uid)
    assert r.status_code == 200, r.text

    resp = await client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    kazananlar = resp.json()["kazananlar"]
    assert kazananlar == [str(uid)]
    return cekilis_id, str(uid)


async def kupon_kullan(client, auth_header, cekilis_id, uid, *, qr_business_id, lat=LAT, lng=LNG, **ek):
    govde = {
        "qr_payload": qr_sign.build_payload(str(qr_business_id)),
        "latitude": lat, "longitude": lng,
    }
    govde.update(ek)
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/kupon/kullan", json=govde,
        headers=auth_header(uid, "user"),
    )


async def _recompute(client, internal_headers, bid):
    await client.post(
        f"/business-api/internal/businesses/{bid}/recompute-stats", headers=internal_headers,
    )


async def bekleme_bitir(uid):
    """test_faz25_checkin.py'deki yardımcının aynısı — normal check-in'in bekleme
    süresini (usable_from) geçmişe çeker, telefonda 5 dk beklemeden test edilsin."""
    from services.business import db
    await db.get_pool().execute(
        "UPDATE check_ins SET usable_from = now() - interval '1 second' WHERE user_id = $1",
        uid,
    )


@pytest.fixture
def qr_sirri(monkeypatch):
    monkeypatch.setenv("QR_SIGNING_SECRET", "test-qr-sirri-cekilis-123")
    return "test-qr-sirri-cekilis-123"


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """test_cekilis_katilim.py'deki fixture'ın aynısı (dosyalar birbirinden BAĞIMSIZ
    — her test dosyası kendi yardımcılarını taşır, projedeki genel desen)."""
    from services.business.routers import cekilis as cekilis_router

    kayitlar: dict[str, dict] = {}

    def kur(menu_id, business_id, food_name="Test Ürünü", active=True):
        kayitlar[str(menu_id)] = {
            "menu_id": str(menu_id), "business_id": str(business_id),
            "food_name": food_name, "active": active,
        }

    async def _sahte(menu_id):
        return kayitlar.get(str(menu_id))

    monkeypatch.setattr(cekilis_router, "_menu_ozet", _sahte)
    return kur


# ---------------------------------------------------------------------------
# Kupon kullanımı — mevcut QR altyapısı (#47), sıra kritik (cekilis.md §7)
# ---------------------------------------------------------------------------
async def test_baska_isletmenin_qri_kupon_kullanimini_gecmez(
    business_client, auth_header, internal_headers, sahte_menu_ozet, qr_sirri
):
    bid, baska_bid, menu_id = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    resp = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=baska_bid,
    )
    assert resp.status_code == 403


async def test_suresi_dolmus_kupon_410(
    business_client, auth_header, internal_headers, sahte_menu_ozet, qr_sirri
):
    """SIRA ÖNEMLİ: QR geçerli + mesafe tamam olsa bile süresi dolmuş kupon 410 döner."""
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    await db.get_pool().execute(
        "UPDATE cekilis_kuponlar SET gecerli_bitis = now() - interval '1 minute' "
        "WHERE cekilis_id = $1", UUID(cekilis_id),
    )

    resp = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=bid,
    )
    assert resp.status_code == 410


async def test_kupon_iki_kez_kullanilmaz(
    business_client, auth_header, internal_headers, sahte_menu_ozet, qr_sirri
):
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    ilk = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=bid,
    )
    assert ilk.status_code == 200, ilk.text
    assert ilk.json()["durum"] == "kullanildi"
    # QR okutulduğu anda hangi ödülü kazandığı ve nerede kazandığı ekranda gösterilir.
    assert ilk.json()["odul_adi"] == "Test Ürünü"
    assert ilk.json()["business_name"] == "Çekilişçi Lokanta"

    ikinci = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=bid,
    )
    assert ikinci.status_code == 409


async def test_kupon_kullanimi_promosyon_check_in_acar(
    business_client, auth_header, internal_headers, sahte_menu_ozet, qr_sirri
):
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    resp = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=bid,
    )
    assert resp.status_code == 200, resp.text

    promosyon = await db.get_pool().fetchval(
        "SELECT promosyon FROM check_ins WHERE user_id = $1 AND business_id = $2",
        UUID(kazanan), bid,
    )
    assert promosyon is True


# ---------------------------------------------------------------------------
# EN KRİTİK TEST — bedava ürünle puan SATIN ALINAMAZ (cekilis.md §4.2)
# ---------------------------------------------------------------------------
async def test_promosyon_ziyaretinin_yildizi_ortalamayi_etkilemez(
    business_client, auth_header, internal_headers, sahte_menu_ozet, qr_sirri
):
    """Kurulum: NORMAL bir kullanıcı check-in yapıp doğrulanmış 3 yıldız verir
    (average_star = average_star_verified = 3.0, count = 1). Çekilişi kazanan,
    kuponunu kullanıp (promosyon check-in açılır) 5 yıldız verir. Recompute'tan
    sonra HER İKİ ortalama da AYNI KALMALI — promosyon oyu sayaçlara hiç girmemeli."""
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    # --- Normal (promosyonsuz) doğrulanmış oy: taban çizgi ---
    normal_uid = uuid4()
    r = await business_client.post(
        f"/business-api/businesses/{bid}/check-in",
        json={"latitude": LAT, "longitude": LNG},
        headers=auth_header(normal_uid, "user"),
    )
    assert r.status_code == 200, r.text
    await bekleme_bitir(normal_uid)
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 3},
        headers=auth_header(normal_uid, "user"),
    )
    await _recompute(business_client, internal_headers, bid)

    taban = (await business_client.get(
        f"/business-api/businesses/{bid}", headers=auth_header(uuid4(), "user"),
    )).json()
    assert taban["count_star"] == 1
    assert taban["average_star"] == 3.0
    assert taban["count_star_verified"] == 1
    assert taban["average_star_verified"] == 3.0

    # --- Kazanan kuponunu kullanır (promosyon check-in açılır) ve 5 yıldız verir ---
    kullan = await kupon_kullan(
        business_client, auth_header, cekilis_id, UUID(kazanan), qr_business_id=bid,
    )
    assert kullan.status_code == 200, kullan.text

    star_resp = await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 5},
        headers=auth_header(UUID(kazanan), "user"),
    )
    assert star_resp.status_code == 200, star_resp.text

    # promosyon_ziyareti damgası satıra gerçekten işlendi mi (recompute'tan ÖNCE de doğru)
    damga = await db.get_pool().fetchval(
        "SELECT promosyon_ziyareti FROM business_stars WHERE sender_id = $1 AND business_id = $2",
        UUID(kazanan), bid,
    )
    assert damga is True

    await _recompute(business_client, internal_headers, bid)

    sonra = (await business_client.get(
        f"/business-api/businesses/{bid}", headers=auth_header(uuid4(), "user"),
    )).json()

    assert sonra["count_star"] == taban["count_star"], "promosyon oyu ham sayaca girdi"
    assert sonra["average_star"] == taban["average_star"], "promosyon oyu ham ortalamayı değiştirdi"
    assert sonra["count_star_verified"] == taban["count_star_verified"], \
        "promosyon oyu doğrulanmış sayaca girdi"
    assert sonra["average_star_verified"] == taban["average_star_verified"], \
        "promosyon oyu doğrulanmış ortalamayı değiştirdi — bedava üründen puan satın alındı"


async def test_dogrula_ucundan_taahhut_kupon_akisinda_da_gecerli(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
):
    """`sha256(seed_aciklandi) == taahhut` — burada da (kupon dosyasında da) sınanır
    çünkü kupon akışı taahhüdün AÇIKLANMASINA bağlı (kazanan olmadan kupon olmaz)."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id, _ = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet,
    )

    resp = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula",
        headers=auth_header(uuid4(), "user"),
    )
    d = resp.json()
    assert hashlib.sha256(bytes.fromhex(d["seed_aciklandi"])).hexdigest() == d["taahhut"]
