"""
#51 — İşletme Çekilişi: iptal + erken çekiliş (hafiza/cekilis.md §5.3, §6.3).

Bu dosya İKİ yeni yeteneği sınar ve ikisinin de EN KRİTİK iddiası aynı:
**bir çekilişi öne almak ya da geri almak, kanıtlanabilirliği bozmamalı.**

  1) İPTAL — yalnızca katılım penceresi AÇIKKEN ve yalnızca SAHİBİ tarafından.
     Pencere kapandıktan sonra iptal BİLEREK yasak: o noktada kullanıcılar sonucu
     bekliyor, katılımcı listesini görüp iptal edebilmek commit-reveal'in adalet
     iddiasını zedelerdi. Katılana bildirim gider, gerekçe saklanır.

  2) ERKEN ÇEKİLİŞ — tuşa basılınca ANINDA çekilmez. drand round'u GELECEKTEKİ bir
     round'a yeniden taahhüt edilir (içeriği hâlâ kimsenin bilemeyeceği bir değer),
     ZSET skoru öne çekilir ve çekilişi MEVCUT worker yapar. `test_erken_cekiliste_
     drand_round_gelecege_taahhut_edilir` bu dosyanın asıl kanıt testidir.

GERÇEK AĞA ÇIKILMAZ: `shared.drand.*` monkeypatch ile sahtelenir (test_cekilis_drand.py
deseninin aynısı). ZSET çağrıları GERÇEK test Redis'ine gider — `sent_mails` autouse
yaması yalnızca `event_bus.publish`'i değiştirir, ham `zadd/zrem`'i etkilemez.
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import redis.asyncio as redis

from shared.event_bus import CEKILIS_ZAMANLAYICI_KEY
from workers.cekilis_worker.worker import tick

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "İptal Lokantası", **ek) -> dict:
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


async def katil(client, auth_header, cekilis_id, uid, *, lat=LAT, lng=LNG, **ek):
    govde = {"latitude": lat, "longitude": lng}
    govde.update(ek)
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/katil", json=govde,
        headers=auth_header(uid, "user"),
    )


async def iptal_et(client, auth_header, cekilis_id, bid, sebep="Ürün tükendi"):
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/iptal", json={"sebep": sebep},
        headers=auth_header(bid, "business"),
    )


async def simdi_cek(client, auth_header, cekilis_id, bid):
    return await client.post(
        f"/business-api/cekilisler/{cekilis_id}/simdi-cek",
        headers=auth_header(bid, "business"),
    )


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """Menu servisine çıkmadan menü özeti — diğer çekiliş test dosyalarındaki fixture'ın
    aynısı (her test dosyası kendi yardımcılarını taşır, projedeki genel desen)."""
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


@pytest_asyncio.fixture
async def kuyruk():
    """GERÇEK test Redis'ine doğrudan bağlantı — ZADD/ZSCORE/ZREM ham çağrılardır."""
    r = redis.from_url(os.environ["REDIS_QUEUE_URL"], decode_responses=True)
    try:
        yield r
    finally:
        await r.aclose()


# ===========================================================================
# 1) İPTAL
# ===========================================================================
async def test_isletme_kendi_cekilisini_iptal_eder(
    business_client, auth_header, sahte_menu_ozet,
):
    """Mutlu yol: durum 'iptal' olur, gerekçe SAKLANIR ve tohum AÇIKLANMAZ.

    Tohumun açıklanmaması kasıtlı: çekilmemiş bir çekilişin tohumunu yayınlamak,
    açıklanmış ama hiç kullanılmamış bir sır bırakırdı."""
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    resp = await iptal_et(business_client, auth_header, cekilis_id, bid, "Ürün tükendi")
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["durum"] == "iptal"
    assert d["iptal_sebebi"] == "Ürün tükendi"
    assert d["iptal_edildi_at"] is not None

    satir = await db.get_pool().fetchrow(
        "SELECT durum, seed_aciklandi, iptal_sebebi FROM cekilisler WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )
    assert satir["durum"] == "iptal"
    assert satir["seed_aciklandi"] is None, "iptal edilen cekilisin tohumu aciklanmamali"
    assert satir["iptal_sebebi"] == "Ürün tükendi"


async def test_baskasinin_cekilisini_iptal_edemez(
    business_client, auth_header, sahte_menu_ozet,
):
    """Sahiplik: başka bir işletme hesabı 403 alır — aksi hâlde herkes herkesin
    çekilişini kapatabilirdi."""
    from services.business import db

    bid, baskasi, menu_id = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await isletme_olustur(business_client, auth_header, baskasi, ad="Rakip Lokanta")
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    resp = await iptal_et(business_client, auth_header, cekilis_id, baskasi)
    assert resp.status_code == 403, resp.text

    durum = await db.get_pool().fetchval(
        "SELECT durum FROM cekilisler WHERE cekilis_id = $1", UUID(cekilis_id),
    )
    assert durum == "katilima_acik", "yetkisiz istek cekilisi degistirmemeli"


async def test_sebepsiz_iptal_reddedilir(business_client, auth_header, sahte_menu_ozet):
    """Gerekçe ZORUNLU (min_length=3): katılana bildirim gidiyorsa açıklaması olmalı."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    bos = await business_client.post(
        f"/business-api/cekilisler/{cekilis_id}/iptal", json={"sebep": ""},
        headers=auth_header(bid, "business"),
    )
    assert bos.status_code == 422

    eksik = await business_client.post(
        f"/business-api/cekilisler/{cekilis_id}/iptal", json={},
        headers=auth_header(bid, "business"),
    )
    assert eksik.status_code == 422


async def test_iptal_sonrasi_katilim_reddedilir(
    business_client, auth_header, sahte_menu_ozet,
):
    """İptal edilen çekilişe katılım 409 — `katil` ucu `durum='katilima_acik'`
    koşuluna bakıyordu, iptal bunu otomatik kapatır."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    await iptal_et(business_client, auth_header, cekilis_id, bid)

    resp = await katil(business_client, auth_header, cekilis_id, uid)
    assert resp.status_code == 409, resp.text


async def test_iptal_edilen_cekilis_zamanlayicidan_dusurulur(
    business_client, auth_header, sahte_menu_ozet, kuyruk,
):
    """ZSET'ten ZREM edilir — bugüne kadar HİÇBİR servis-tarafı kod ZSET'ten
    silmiyordu; öksüz üye kalsaydı worker vakti gelince boşuna /cek POST ederdi."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    assert await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, cekilis_id) is not None

    await iptal_et(business_client, auth_header, cekilis_id, bid)

    assert await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, cekilis_id) is None


async def test_iptalde_katilana_bildirim_gider(
    business_client, auth_header, sahte_menu_ozet, monkeypatch,
):
    """Katılan herkes EVENT_PUSH_CEKILIS_IPTAL alır ve mesaj GEREKÇEYİ taşır —
    kullanıcı katıldığı bir çekilişin sessizce kaybolmasıyla karşılaşmamalı."""
    from shared import event_bus as eb

    yayinlar: list[tuple[str, dict]] = []

    async def sahte_publish(stream, fields, **kwargs):
        yayinlar.append((stream, fields))
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte_publish)

    bid, menu_id, uid1, uid2 = uuid4(), uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    assert (await katil(business_client, auth_header, cekilis_id, uid1)).status_code == 200
    assert (await katil(business_client, auth_header, cekilis_id, uid2)).status_code == 200

    resp = await iptal_et(business_client, auth_header, cekilis_id, bid, "Dükkân kapandı")
    assert resp.status_code == 200, resp.text
    assert resp.json()["bildirilen_katilimci"] == 2

    iptal_yayinlari = [f for _s, f in yayinlar if f.get("type") == eb.EVENT_PUSH_CEKILIS_IPTAL]
    assert len(iptal_yayinlari) == 2
    assert {f["recipient_id"] for f in iptal_yayinlari} == {str(uid1), str(uid2)}
    assert "Dükkân kapandı" in iptal_yayinlari[0]["body"]


async def test_katilim_penceresi_kapandiktan_sonra_iptal_edilemez(
    business_client, auth_header, sahte_menu_ozet,
):
    """Pencere kapandıysa 409. Bu, bu özelliğin EN ÖNEMLİ sınırı: katılımcı listesi
    kesinleştikten sonra iptal edebilmek, "istemediğim kişiler var" diye çekilişten
    kaçmayı mümkün kılar ve commit-reveal'in adalet iddiasını zedelerdi."""
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]

    # Katılım penceresini GEÇMİŞE kaydır — 1 saatlik pencerenin dolmasını beklemeden.
    # BAŞLANGIÇ da kaydırılmalı: tabloda CHECK (katilim_bitis > katilim_baslangic) var,
    # yalnızca bitişi geriye çekmek kısıtı ihlal eder.
    await db.get_pool().execute(
        "UPDATE cekilisler "
        "   SET katilim_baslangic = now() - interval '2 hours', "
        "       katilim_bitis     = now() - interval '1 minute' "
        " WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )

    resp = await iptal_et(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 409, resp.text

    durum = await db.get_pool().fetchval(
        "SELECT durum FROM cekilisler WHERE cekilis_id = $1", UUID(cekilis_id),
    )
    assert durum == "katilima_acik"


async def test_cekilmis_cekilis_iptal_edilemez(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
):
    """Çekilmiş çekiliş terminaldir — 409. Kuponlar dağıtıldıktan sonra geri alma yok."""
    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text

    resp = await iptal_et(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 409, resp.text


# ===========================================================================
# 2) ERKEN ÇEKİLİŞ
# ===========================================================================
async def test_erken_cekiliste_drand_round_gelecege_taahhut_edilir(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu, monkeypatch,
):
    """BU DOSYANIN ASIL KANIT TESTİ (cekilis.md §5.3).

    Erken çekilişte drand round'u yeniden taahhüt edilir. Yeni round, `round_for_time`a
    GELECEKTEKİ bir zamanla sorulmalıdır — geçmişteki bir round'a taahhüt etmek, değeri
    zaten bilinebilir olduğu için kanıtı sahte hâle getirirdi.

    Ayrıca `katilim_bitis` de öne çekilir: aksi hâlde çekiliş yapıldıktan sonra `/katil`
    ucu hâlâ "pencere açık" görür ve kimsenin kazanamayacağı bir çekilişe katılım kabul
    ederdi."""
    sorulan_zamanlar: list[float] = []

    async def sahte_round_for_time(target_unix: float) -> int:
        sorulan_zamanlar.append(target_unix)
        return 9_000_000 + int(target_unix) % 1000

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    # 48 saatlik pencere: erken çekilişin gerçekten "erken" olması için geniş olmalı.
    acilis = await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )
    cekilis_id = acilis.json()["cekilis_id"]
    acilis_round = acilis.json()["drand_round"]
    await katil(business_client, auth_header, cekilis_id, uid)

    istek_ani = datetime.now(timezone.utc)
    resp = await simdi_cek(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 202, resp.text

    # Yeni round GELECEK bir zaman için sorulmuş olmalı.
    yeni_zaman_sorusu = sorulan_zamanlar[-1]
    assert yeni_zaman_sorusu > istek_ani.timestamp(), (
        "erken cekiliste drand round'u GELECEKTEKI bir ana taahhut edilmeli; "
        "gecmisteki bir round'un degeri zaten bilinebilir olurdu"
    )

    from services.business import db
    satir = await db.get_pool().fetchrow(
        "SELECT drand_round, erken_cekildi, katilim_bitis, taahhut, durum "
        "  FROM cekilisler WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )
    assert satir["erken_cekildi"] is True
    assert satir["drand_round"] != acilis_round, "round yeniden taahhut edilmeliydi"
    assert satir["katilim_bitis"] <= istek_ani + timedelta(
        seconds=cekilis_router_modulu.ERKEN_CEKILIS_GECIKME_S + 5,
    ), "katilim penceresi de one cekilmeliydi"
    assert satir["durum"] == "katilima_acik", "202: cekilis HENUZ yapilmadi, zamanlandi"

    # Açılışta yayınlanan taahhüde (sha256(seed)) DOKUNULMAMALI — erken çekiliş
    # commit-reveal'in birinci katmanını etkilemez.
    assert satir["taahhut"] == acilis.json()["taahhut"]


async def test_erken_cekilis_zamanlayici_skorunu_one_ceker(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu,
    monkeypatch, kuyruk,
):
    """Erken çekiliş YENİ bir mekanizma kurmaz: mevcut ZSET zamanlayıcısının skorunu
    öne çeker. Redis ZADD var olan üyenin skorunu üzerine yazar."""
    async def sahte_round_for_time(target_unix: float) -> int:
        return 9_123_456

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    eski_skor = await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)

    resp = await simdi_cek(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 202, resp.text

    yeni_skor = await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)
    assert yeni_skor is not None
    assert yeni_skor < eski_skor, "ZSET skoru one cekilmeliydi"
    beklenen = datetime.fromisoformat(resp.json()["cekilis_zamani"]).timestamp()
    assert abs(yeni_skor - beklenen) < 5

    await kuyruk.zrem(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)


async def test_erken_cekilisten_sonra_worker_cekilisi_yapar(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu,
    monkeypatch, kuyruk,
):
    """Uçtan uca: erken çekiliş → worker tick → çekiliş yapıldı, kupon oluştu.

    Çekilişi yapan hâlâ MEVCUT worker; `simdi-cek` yalnızca zamanı öne alıyor."""
    from services.business import db

    async def sahte_round_for_time(target_unix: float) -> int:
        return 9_123_456

    async def sahte_fetch_randomness(round_no: int) -> bytes:
        return bytes.fromhex("ab" * 32)

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)
    monkeypatch.setattr(cekilis_router_modulu.drand, "fetch_randomness", sahte_fetch_randomness)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    assert (await simdi_cek(
        business_client, auth_header, cekilis_id, bid,
    )).status_code == 202

    # Worker'ın "zamanı geldi" demesi için skoru geçmişe zorla (90 sn beklemeyelim) —
    # test_cekilis_zamanlayici.py'deki aynı desen.
    await kuyruk.zadd(CEKILIS_ZAMANLAYICI_KEY, {cekilis_id: 0})
    await tick(kuyruk, business_client)

    satir = await db.get_pool().fetchrow(
        "SELECT durum, seed_aciklandi, drand_kullanildi, erken_cekildi "
        "  FROM cekilisler WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )
    assert satir["durum"] == "cekildi"
    assert satir["seed_aciklandi"] is not None, "cekilisten sonra tohum aciklanmali"
    assert satir["drand_kullanildi"] is True, "erken cekiliste de drand kaniti korunmali"
    assert satir["erken_cekildi"] is True

    kupon_sayisi = await db.get_pool().fetchval(
        "SELECT count(*) FROM cekilis_kuponlar WHERE cekilis_id = $1", UUID(cekilis_id),
    )
    assert kupon_sayisi == 1


async def test_katilimcisiz_cekilis_erken_cekilemez(
    business_client, auth_header, sahte_menu_ozet,
):
    """Kimse katılmadıysa 409 — çekilecek kimse yok, doğru eylem iptal."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )).json()["cekilis_id"]

    resp = await simdi_cek(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 409, resp.text
    assert "iptal" in resp.json()["detail"].lower()


async def test_baskasinin_cekilisini_erken_cekemez(
    business_client, auth_header, sahte_menu_ozet,
):
    """Sahiplik erken çekilişte de geçerli — 403."""
    bid, baskasi, menu_id, uid = uuid4(), uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await isletme_olustur(business_client, auth_header, baskasi, ad="Rakip Lokanta")
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    resp = await simdi_cek(business_client, auth_header, cekilis_id, baskasi)
    assert resp.status_code == 403, resp.text


async def test_odul_adedi_katilimcidan_fazlaysa_uyari_doner(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu, monkeypatch,
):
    """Erken çekiliş "herkes kazanır" durumunu çok daha olası kılıyor (kimse katılmaya
    fırsat bulamadan çekiliyor). Engellemiyoruz — işletmenin kararı — ama sessiz de
    geçmiyoruz: yanıtta uyarı döner."""
    async def sahte_round_for_time(target_unix: float) -> int:
        return 9_123_456

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
        katilim_saat=48, odul_adet=5,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    resp = await simdi_cek(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 202, resp.text
    d = resp.json()
    assert d["katilimci_sayisi"] == 1
    assert d["odul_adet"] == 5
    assert d["uyari"] is not None and "herkes kazanacak" in d["uyari"]


async def test_zamanlayiciya_yazilamazsa_erken_cekilis_geri_alinir(
    business_client, auth_header, sahte_menu_ozet, cekilis_router_modulu, monkeypatch,
):
    """ZADD patlarsa DB değişikliği GERİ ALINIR ve 503 döner.

    `create_cekilis`teki telafi eyleminin kardeşi ama farkı var: orada çekiliş iptal
    ediliyordu, burada iptal AŞIRI olurdu (çekiliş geçerli, yalnızca erkene alınamadı) —
    eski zaman ve round geri yazılır, işletme tekrar dener. Yarım kalmış durum
    (DB erken, ZSET geç) bırakmıyoruz."""
    from services.business import db

    async def sahte_round_for_time(target_unix: float) -> int:
        return 9_123_456

    monkeypatch.setattr(cekilis_router_modulu.drand, "round_for_time", sahte_round_for_time)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet, katilim_saat=48,
    )).json()["cekilis_id"]
    await katil(business_client, auth_header, cekilis_id, uid)

    onceki = await db.get_pool().fetchrow(
        "SELECT katilim_bitis, drand_round FROM cekilisler WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )

    # ZADD'i patlat — ZREM'e dokunma (iptal testleri etkilenmesin).
    from shared import event_bus as eb
    gercek_get_queue = eb.get_queue

    class PatlayanZadd:
        def __init__(self, ic):
            self._ic = ic

        async def zadd(self, *a, **kw):
            raise ConnectionError("kuyruk Redis erişilemez")

        def __getattr__(self, ad):
            return getattr(self._ic, ad)

    monkeypatch.setattr(eb, "get_queue", lambda: PatlayanZadd(gercek_get_queue()))

    resp = await simdi_cek(business_client, auth_header, cekilis_id, bid)
    assert resp.status_code == 503, resp.text

    sonraki = await db.get_pool().fetchrow(
        "SELECT katilim_bitis, drand_round, erken_cekildi, durum "
        "  FROM cekilisler WHERE cekilis_id = $1",
        UUID(cekilis_id),
    )
    assert sonraki["katilim_bitis"] == onceki["katilim_bitis"], "katilim_bitis geri alinmaliydi"
    assert sonraki["drand_round"] == onceki["drand_round"], "drand_round geri alinmaliydi"
    assert sonraki["erken_cekildi"] is False
    assert sonraki["durum"] == "katilima_acik", "cekilis iptal EDILMEMELI, sadece geri alinmali"
