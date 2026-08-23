"""
#51 — İşletme Çekilişi: katılım tarafı (hafiza/cekilis.md).

Bu dosyanın sınadığı şey "uç 200 dönüyor mu" değil, çekilişin İKİ TEMEL İDDİASI:

  1) Taahhüt katılım açılmadan önce yayınlanır, seed HİÇBİR zaman dışarı sızmaz.
  2) Katılım fiziksel bir kısıtla korunur (SUNUCU ölçtüğü mesafe + is_mock freni)
     ve bir kullanıcı bir çekilişe yalnızca BİR kez katılabilir.

Kazanan seçiminin DETERMİNİZMİ (aynı tohum + aynı katılımcı → aynı kazanan) ve
taahhüt doğrulaması burada; kupon kullanımı ve manipülasyon koruması
test_cekilis_dogrulama.py'de.
"""

import hashlib
import hmac
from uuid import UUID, uuid4

import pytest

# Ankara Kızılay — diğer cekilis/check-in testleriyle AYNI referans nokta.
LAT, LNG = 39.9208, 32.8541

# ~13 km kuzey. Varsayılan katılım yarıçapı (10 km) dışında, kesin biçimde.
UZAK_LAT = LAT + 0.12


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


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """Menu servisinin internal ucunu taklit eder — business ile menu AYRI ASGI
    uygulamaları (database-per-service), testte aralarında gerçek HTTP yok.
    Köprüyü (_menu_ozet) monkeypatch etmek `sahte_checkin` (test_faz25_checkin.py)
    deseninin aynısı: sınadığımız şey HTTP'nin kendisi değil, cevabın NASIL
    YORUMLANDIĞI."""
    from services.business.routers import cekilis as cekilis_router

    kayitlar: dict[str, dict] = {}

    def kur(menu_id, business_id, food_name="Test Ürünü", active=True):
        kayitlar[str(menu_id)] = {
            "menu_id": str(menu_id),
            "business_id": str(business_id),
            "food_name": food_name,
            "active": active,
        }

    async def _sahte(menu_id):
        return kayitlar.get(str(menu_id))

    monkeypatch.setattr(cekilis_router, "_menu_ozet", _sahte)
    return kur


# ---------------------------------------------------------------------------
# Taahhüt — commit-reveal'ın "commit" tarafı
# ---------------------------------------------------------------------------
async def test_cekilis_olustur_taahhut_doner_seed_gizli(business_client, auth_header, sahte_menu_ozet):
    """Yanıt sha256 taahhüdünü taşır ama seed'e dair HİÇBİR iz taşımaz."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text
    d = resp.json()
    assert len(d["taahhut"]) == 64, "sha256 hex 64 karakter olmalı"
    assert "seed" not in d
    assert d["durum"] == "katilima_acik"
    assert d["seed_aciklandi"] is None, "katılım açılmadan seed açıklanamaz"


async def test_baska_isletmenin_menusuyle_cekilis_acilmaz_404(
    business_client, auth_header, sahte_menu_ozet
):
    """menu_id doğrulaması Menu servisinin internal ucundan geçer — sahiplik atlanamaz."""
    bid, baska_bid, menu_id = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    # Ürün BAŞKA işletmeye ait olarak kaydedilir.
    sahte_menu_ozet(menu_id, baska_bid)

    resp = await business_client.post(
        "/business-api/cekilisler",
        json={"menu_id": str(menu_id), "odul_adet": 1, "katilim_saat": 1,
              "kupon_gecerlilik_gun": 7, "katilim_yaricap_m": 10_000},
        headers=auth_header(bid, "business"),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Katılım — mesafe SUNUCUDA ölçülür, sahte konum reddedilir
# ---------------------------------------------------------------------------
async def test_yaricap_disindan_katilim_409(business_client, auth_header, sahte_menu_ozet):
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    resp = await katil(business_client, auth_header, cekilis_id, uid, lat=UZAK_LAT)
    assert resp.status_code == 409


async def test_sahte_konum_ile_katilim_409(business_client, auth_header, sahte_menu_ozet):
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    resp = await katil(business_client, auth_header, cekilis_id, uid, is_mock=True)
    assert resp.status_code == 409


async def test_ikinci_katilim_409(business_client, auth_header, sahte_menu_ozet):
    """`PRIMARY KEY (cekilis_id, user_id)` — tek katılım garantisi."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    ilk = await katil(business_client, auth_header, cekilis_id, uid)
    assert ilk.status_code == 200, ilk.text
    ikinci = await katil(business_client, auth_header, cekilis_id, uid)
    assert ikinci.status_code == 409


# ---------------------------------------------------------------------------
# Çekiliş — determinizm + bağımsız doğrulanabilirlik (cekilis.md §5, §10)
# ---------------------------------------------------------------------------
async def test_cekilis_determinizm(
    business_client, auth_header, sahte_menu_ozet, internal_headers
):
    """AYNI tohum + AYNI katılımcı listesi → AYNI kazanan. Test, sunucunun formülünü
    (`hmac.new(seed, f"{cekilis_id}:{user_id}", sha256)`) BAĞIMSIZ olarak kendi
    içinde de hesaplayıp karşılaştırır — asıl kanıt bu (cekilis.md §10)."""
    from services.business import db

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
    assert cek.json()["kazananlar"] == beklenen_kazanan


async def test_katilimcisiz_cekilis_iptal_edilir(
    business_client, auth_header, sahte_menu_ozet, internal_headers
):
    """Çekilecek kimse yoksa çekiliş İPTAL edilir; tohum açıklanmaz (boşuna)."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text
    assert cek.json() == {"durum": "iptal", "kazananlar": []}

    dogrula = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula",
        headers=auth_header(uuid4(), "user"),
    )
    assert dogrula.json()["seed_aciklandi"] is None


async def test_dogrula_ucunda_taahhut_esler(
    business_client, auth_header, sahte_menu_ozet, internal_headers
):
    """`sha256(seed_aciklandi) == taahhut` — herkesin bağımsız kontrol edebileceği iddia."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)
    await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )

    resp = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}/dogrula",
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["seed_aciklandi"] is not None
    assert hashlib.sha256(bytes.fromhex(d["seed_aciklandi"])).hexdigest() == d["taahhut"]
    assert d["katilimcilar"] == [str(uid)]
    assert d["kazananlar"] == [str(uid)]


# ---------------------------------------------------------------------------
# Tekil detay + Kuponlarım — mobil Detay/Kuponlarım ekranlarının dayandığı uçlar
# ---------------------------------------------------------------------------
async def test_tekil_cekilis_isletme_bilgisiyle_doner(business_client, auth_header, sahte_menu_ozet):
    """`GET /cekilisler/{id}` — Detay ekranı işletme adı/foto olmadan anlamsız;
    `get()`'in `feed()` ile AYNI JOIN'i kullandığının kanıtı."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid, ad="Kuponcu Fırın")
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    resp = await business_client.get(
        f"/business-api/cekilisler/{cekilis_id}", headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["cekilis_id"] == cekilis_id
    assert d["business_name"] == "Kuponcu Fırın"


async def test_tekil_cekilis_bulunamazsa_404(business_client, auth_header):
    resp = await business_client.get(
        f"/business-api/cekilisler/{uuid4()}", headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 404


async def test_kuponlarim_kazanani_listeler(
    business_client, auth_header, sahte_menu_ozet, internal_headers,
):
    """`GET /cekilisler/kuponlarim` — kazanan kendi kuponunu, kazanmayan HİÇBİR şey görmemeli."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid, ad="Kupon Veren İşletme")
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]

    kazanan, kaybeden = uuid4(), uuid4()
    for uid in (kazanan, kaybeden):
        assert (await katil(business_client, auth_header, cekilis_id, uid)).status_code == 200

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    gercek_kazanan = UUID(cek.json()["kazananlar"][0])
    kaybeden_uid = kaybeden if gercek_kazanan != kaybeden else kazanan
    kazanan_uid = gercek_kazanan

    kuponlarim_kazanan = await business_client.get(
        "/business-api/cekilisler/kuponlarim", headers=auth_header(kazanan_uid, "user"),
    )
    assert kuponlarim_kazanan.status_code == 200
    kuponlar = kuponlarim_kazanan.json()
    assert len(kuponlar) == 1
    assert kuponlar[0]["cekilis_id"] == cekilis_id
    assert kuponlar[0]["durum"] == "olusturuldu"
    assert kuponlar[0]["business_name"] == "Kupon Veren İşletme"

    kuponlarim_kaybeden = await business_client.get(
        "/business-api/cekilisler/kuponlarim", headers=auth_header(kaybeden_uid, "user"),
    )
    assert kuponlarim_kaybeden.json() == []
