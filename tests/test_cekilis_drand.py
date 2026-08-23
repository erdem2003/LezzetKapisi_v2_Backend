"""
#51 SS5.3 — drand (League of Entropy) katmani (shared/drand.py).

GERCEK AGA CIKMAZ: `shared.drand.round_for_time` ve `shared.drand.fetch_randomness`
monkeypatch ile sahtelenir (CI'de dis servise bagimlilik YASAK, `sent_mails`
fixture'inin ayni felsefesi). Bu dosyanin sinadigi sey uc iddia:

  1) Round basariyla taahhut edilirse `drand_round` DB'de saklanir.
  2) drand kullanilirsa final_seed = HMAC(seed, rastgelelik) ile kazananlar
     hesaplanir — test bunu BAGIMSIZ olarak kendi icinde de uretip esler.
  3) drand ERISILEMEZSE (round_for_time patlar YA DA fetch_randomness None
     doner) cekilis yine de basariyla acilir/cekilir — FALLBACK'in calistiginin
     kaniti, bu ozelligin "drand olmadan da calisir" garantisi.
"""

import hashlib
import hmac
from uuid import UUID, uuid4

import pytest

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "Drand Lokanta", **ek) -> dict:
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


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """test_cekilis_katilim.py'deki fixture'in aynisi — her test dosyasi kendi
    yardimcilarini tasir (projedeki genel desen)."""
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


@pytest.fixture
def cekilis_router_modulu():
    from services.business.routers import cekilis as cekilis_router
    return cekilis_router


# ---------------------------------------------------------------------------
# 1) Taahhüt — round başarıyla hesaplanırsa DB'de saklanır
# ---------------------------------------------------------------------------
async def test_drand_round_basariyla_hesaplanirsa_taahhut_edilir(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu, monkeypatch,
):
    """`round_for_time` sabit bir round döndürsün → çekiliş oluşturulunca
    yanıtta (ve DB'de) `drand_round` dolu olmalı."""
    async def sahte_round_for_time(target_unix: float) -> int:
        return 123_456

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)

    assert resp.status_code == 201, resp.text
    d = resp.json()
    assert d["drand_round"] == 123_456
    assert d["drand_kullanildi"] is False, "cekilis henuz cekilmedi, kullanildi hala False olmali"


# ---------------------------------------------------------------------------
# 2) EN KRİTİK TEST — drand erişilemezse FALLBACK çalışır, çekiliş yine tamamlanır
# ---------------------------------------------------------------------------
async def test_drand_rastgeleligi_alinamazsa_tohum_tek_moda_dusulur(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
    cekilis_router_modulu, monkeypatch,
):
    """`fetch_randomness` None dönsün (drand erişilemez senaryosu) → çekiliş yine
    başarıyla çekilir, `drand_kullanildi=False` kalır ve kazananlar DÜZ seed ile
    hesaplananlarla eşleşir — bu, özelliğin drand OLMADAN da çalışmaya devam
    ettiğinin kanıtıdır."""
    from services.business import db

    async def sahte_round_for_time(target_unix: float) -> int:
        return 999_999

    async def sahte_fetch_randomness_none(round_no: int):
        return None

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)
    monkeypatch.setattr(cekilis_router_modulu.drand, "fetch_randomness", sahte_fetch_randomness_none)

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    katilimcilar = [uuid4() for _ in range(3)]
    for uid in katilimcilar:
        r = await katil(business_client, auth_header, cekilis_id, uid)
        assert r.status_code == 200, r.text

    seed = await db.get_pool().fetchval(
        "SELECT seed FROM cekilis_gizli WHERE cekilis_id = $1", UUID(cekilis_id)
    )
    assert seed is not None

    def skor(uid: str) -> str:
        return hmac.new(bytes(seed), f"{cekilis_id}:{uid}".encode(), hashlib.sha256).hexdigest()

    beklenen_kazanan = sorted((str(u) for u in katilimcilar), key=skor)[:1]

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text
    assert cek.json()["kazananlar"] == beklenen_kazanan, "duz seed ile hesaplanan kazanan farkli cikti"

    dogrula = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula",
        headers=auth_header(uuid4(), "user"),
    )
    d = dogrula.json()
    assert d["drand_round"] == 999_999, "round taahhut edilmisti, hala DB'de gorunmeli"
    assert d["drand_kullanildi"] is False, "drand erisilemedi, fallback GORUNUR olmali"


# ---------------------------------------------------------------------------
# 3) drand rastgeleligi BAŞARIYLA alınırsa final_seed ile kazananlar hesaplanır
# ---------------------------------------------------------------------------
async def test_drand_kullanilirsa_final_seed_ile_kazananlar_hesaplanir(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
    cekilis_router_modulu, monkeypatch,
):
    """`fetch_randomness` sabit bir rastgelelik döndürsün → `drand_kullanildi=True`
    olsun VE test kendi içinde final_seed = HMAC(seed, rastgelelik) ile kazananları
    BAĞIMSIZ hesaplayıp sunucununkiyle eşleştirsin."""
    from services.business import db

    SABIT_ROUND = 42_000
    SABIT_RASTGELELIK = bytes.fromhex("ab" * 32)

    async def sahte_round_for_time(target_unix: float) -> int:
        return SABIT_ROUND

    async def sahte_fetch_randomness(round_no: int) -> bytes:
        assert round_no == SABIT_ROUND
        return SABIT_RASTGELELIK

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)
    monkeypatch.setattr(cekilis_router_modulu.drand, "fetch_randomness", sahte_fetch_randomness)

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    katilimcilar = [uuid4() for _ in range(3)]
    for uid in katilimcilar:
        r = await katil(business_client, auth_header, cekilis_id, uid)
        assert r.status_code == 200, r.text

    seed = await db.get_pool().fetchval(
        "SELECT seed FROM cekilis_gizli WHERE cekilis_id = $1", UUID(cekilis_id)
    )
    assert seed is not None

    final_seed = hmac.new(bytes(seed), SABIT_RASTGELELIK, hashlib.sha256).digest()

    def skor(uid: str) -> str:
        return hmac.new(final_seed, f"{cekilis_id}:{uid}".encode(), hashlib.sha256).hexdigest()

    beklenen_kazanan = sorted((str(u) for u in katilimcilar), key=skor)[:1]

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text
    assert cek.json()["kazananlar"] == beklenen_kazanan

    dogrula = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula",
        headers=auth_header(uuid4(), "user"),
    )
    d = dogrula.json()
    assert d["drand_round"] == SABIT_ROUND
    assert d["drand_kullanildi"] is True
    assert d["kazananlar"] == beklenen_kazanan


# ---------------------------------------------------------------------------
# 4) round_for_time PATLARSA — best-effort'un çalıştığının kanıtı
# ---------------------------------------------------------------------------
async def test_round_for_time_patlarsa_cekilis_yine_de_acilir(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu, monkeypatch,
):
    """`round_for_time` exception fırlatsın → `create_cekilis` yine de 201 döner,
    `drand_round=None` — best-effort'un ÇALIŞTIĞININ kanıtı (drand hiçbir zaman
    çekiliş açmayı engellemez)."""
    async def patlayan_round_for_time(target_unix: float):
        raise ConnectionError("drand'e erisilemedi (test)")

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", patlayan_round_for_time)

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)

    assert resp.status_code == 201, resp.text
    d = resp.json()
    assert d["drand_round"] is None
    assert d["drand_kullanildi"] is False
