"""
#51 — İşletme Çekilişi: Dilim B — zamanlayıcı + bildirimler (hafiza/cekilis.md §6.3, §9).

Bu dosya ÜÇ iddiayı sınar:

  1) Çekiliş açılınca `cekilis:zamanlayici` ZSET'ine GERÇEK test Redis'inde kaydedilir.
     Bu ham bir ZADD (`event_bus.get_queue().zadd`) — `sent_mails` autouse yaması
     yalnızca `event_bus.publish`'i değiştirir, bu çağrıyı ETKİLEMEZ (conftest.py notu).
  2) ZADD KRİTİKTİR, best-effort DEĞİL: kuyruğa yazılamazsa çekiliş 503 ile İPTAL
     edilir — yarım kalmış "katilima_acik ama hiç çekilmeyecek" bir satır kalmaz.
  3) `cekilis_worker.worker.tick()` süresi geçmiş bir çekilişi bulup internal /cek
     ucunu tetikler, ZSET'ten düşürür; "yeni çekiliş" ve "kazandın" bildirimleri
     STREAM_PUSH üzerinden best-effort yayınlanır (create_campaign deseninin aynısı).

Katılım/kupon/manipülasyon koruması testleri test_cekilis_katilim.py ve
test_cekilis_dogrulama.py'de — burada TEKRARLANMAZ.
"""

import os
from datetime import datetime
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import redis.asyncio as redis

from shared.event_bus import CEKILIS_ZAMANLAYICI_KEY
from workers.cekilis_worker.worker import tick

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "Zamanlayıcı Lokanta", **ek) -> dict:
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


@pytest.fixture
def sahte_menu_ozet(monkeypatch):
    """test_cekilis_katilim.py'deki fixture'ın aynısı — dosyalar birbirinden BAĞIMSIZ
    (her test dosyası kendi yardımcılarını taşır, projedeki genel desen)."""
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


@pytest_asyncio.fixture
async def kuyruk():
    """GERÇEK test Redis'ine (REDIS_QUEUE_URL) doğrudan bağlantı — ZADD/ZSCORE/ZREM,
    `sent_mails` yamasının etkilemediği ham çağrılar (conftest.py notu)."""
    r = redis.from_url(os.environ["REDIS_QUEUE_URL"], decode_responses=True)
    try:
        yield r
    finally:
        await r.aclose()


# ---------------------------------------------------------------------------
# 1) Çekiliş açılınca zamanlayıcıya kaydedilir — KRİTİK yol
# ---------------------------------------------------------------------------
async def test_cekilis_acilinca_zamanlayiciya_kaydedilir(
    business_client, auth_header, sahte_menu_ozet, kuyruk,
):
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text
    d = resp.json()

    skor = await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, d["cekilis_id"])
    assert skor is not None, "çekiliş ZSET'e hiç girmemiş"

    beklenen = datetime.fromisoformat(d["katilim_bitis"]).timestamp()
    assert abs(skor - beklenen) < 5, "ZSET skoru katilim_bitis ile eşleşmiyor"

    await kuyruk.zrem(CEKILIS_ZAMANLAYICI_KEY, d["cekilis_id"])


async def test_zamanlayiciya_yazilamazsa_503_ve_cekilis_iptal_edilir(
    business_client, auth_header, sahte_menu_ozet, monkeypatch,
):
    """ZADD patlarsa (kuyruk erişilemez) çekiliş İPTAL edilir ve 503 döner — DB'de
    yarım kalmış 'katilima_acik ama hiç çekilmeyecek' bir satır kalmaması içindir
    (cekilis.md §6.3, #21 e-posta doğrulama koduyla AYNI kategoride bir garanti)."""
    from services.business import db
    from shared import event_bus as eb

    class PatlayanKuyruk:
        async def zadd(self, *a, **kw):
            raise ConnectionError("kuyruk Redis erişilemez")

    monkeypatch.setattr(eb, "get_queue", lambda: PatlayanKuyruk())

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 503

    durum = await db.get_pool().fetchval(
        "SELECT durum FROM cekilisler WHERE business_id = $1", bid,
    )
    assert durum == "iptal", "ZADD basarisiz olunca cekilis fail-closed iptal edilmeli"


# ---------------------------------------------------------------------------
# 2) Worker — süresi geçmiş çekilişi çeker, ZSET'ten düşürür
# ---------------------------------------------------------------------------
async def test_worker_tick_sureyi_gecmis_cekilisi_ceker(
    business_client, auth_header, sahte_menu_ozet, kuyruk,
):
    """`tick()`, ZSET'te skoru geçmişte olan bir çekilişi bulup internal /cek ucunu
    tetikler; başarıdan sonra kayıt ZSET'ten düşer — worker "artık zamanlanmasın"
    kararını burada verir (cekilis.md §6.3, router değil worker sorumlu)."""
    from services.business import db

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    r = await katil(business_client, auth_header, cekilis_id, uid)
    assert r.status_code == 200, r.text

    # ZSET skorunu GEÇMİŞE zorla — gerçek katılım penceresini (1 saat) beklemeden
    # worker'ın "süresi geçti" demesini test eder.
    await kuyruk.zadd(CEKILIS_ZAMANLAYICI_KEY, {cekilis_id: 0})

    # business_client zaten ASGITransport ile business app'ine bağlı; worker'ın
    # httpx.AsyncClient'ı yerine BUNU kullanmak testin ağa hiç çıkmamasını sağlar.
    await tick(kuyruk, business_client)

    durum = await db.get_pool().fetchval(
        "SELECT durum FROM cekilisler WHERE cekilis_id = $1", UUID(cekilis_id),
    )
    assert durum == "cekildi"

    skor = await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)
    assert skor is None, "çekilen çekiliş ZSET'te kalmamalı"


async def test_worker_tick_bos_zamanlarda_hicbir_sey_yapmaz(business_client, kuyruk):
    """Skoru gelecekte olan (ya da hiç olmayan) kayıtlara dokunulmaz — regresyon freni."""
    fake_id = str(uuid4())
    await kuyruk.zadd(CEKILIS_ZAMANLAYICI_KEY, {fake_id: 9_999_999_999})  # uzak gelecek
    try:
        await tick(kuyruk, business_client)
        skor = await kuyruk.zscore(CEKILIS_ZAMANLAYICI_KEY, fake_id)
        assert skor == 9_999_999_999.0
    finally:
        await kuyruk.zrem(CEKILIS_ZAMANLAYICI_KEY, fake_id)


# ---------------------------------------------------------------------------
# 3) Bildirimler — STREAM_PUSH üzerinden, best-effort (event_bus.publish yamalı)
# ---------------------------------------------------------------------------
async def test_yeni_cekilis_bildirimi_yayinlanir(
    business_client, auth_header, sahte_menu_ozet, monkeypatch,
):
    """Bu işletmeye DAHA ÖNCE oy vermiş kullanıcı, çekiliş açılınca
    EVENT_PUSH_CEKILIS_YENI bildirimi alır (create_campaign'in followers_nearby
    deseninin aynısı — coğrafi değil İLGİSEL yakınlık)."""
    from shared import event_bus as eb

    yayinlar: list[tuple[str, dict]] = []

    async def sahte_publish(stream, fields, **kwargs):
        yayinlar.append((stream, fields))
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte_publish)

    bid, menu_id, takipci = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    oy = await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 4},
        headers=auth_header(takipci, "user"),
    )
    assert oy.status_code == 200, oy.text

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text

    yeni_cekilis_yayinlari = [f for s, f in yayinlar if f.get("type") == eb.EVENT_PUSH_CEKILIS_YENI]
    assert len(yeni_cekilis_yayinlari) == 1
    assert yeni_cekilis_yayinlari[0]["recipient_id"] == str(takipci)
    assert yeni_cekilis_yayinlari[0]["cekilis_id"] == resp.json()["cekilis_id"]


async def test_kazanma_bildirimi_yayinlanir(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    """Çekiliş çekilince kazanana EVENT_PUSH_CEKILIS_KAZANDIN bildirimi gider."""
    from shared import event_bus as eb

    yayinlar: list[tuple[str, dict]] = []

    async def sahte_publish(stream, fields, **kwargs):
        yayinlar.append((stream, fields))
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte_publish)

    bid, menu_id, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    cekilis_id = (await cekilis_ac(
        business_client, auth_header, bid, menu_id, sahte_menu_ozet,
    )).json()["cekilis_id"]
    r = await katil(business_client, auth_header, cekilis_id, uid)
    assert r.status_code == 200, r.text

    cek = await business_client.post(
        f"/business-api/internal/cekilisler/{cekilis_id}/cek", headers=internal_headers,
    )
    assert cek.status_code == 200, cek.text

    kazanma_yayinlari = [f for s, f in yayinlar if f.get("type") == eb.EVENT_PUSH_CEKILIS_KAZANDIN]
    assert len(kazanma_yayinlari) == 1
    assert kazanma_yayinlari[0]["recipient_id"] == str(uid)
    assert kazanma_yayinlari[0]["cekilis_id"] == cekilis_id


async def test_bildirim_yayinlanamasa_da_cekilis_acik_kalir(
    business_client, auth_header, sahte_menu_ozet, kuyruk_bozuk,
):
    """`STREAM_PUSH` publish'i patlasa bile 201 döner — bildirim best-effort'tur,
    ZADD'in aksine kullanıcının işlemini (çekilişi açmayı) ENGELLEMEZ."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert resp.status_code == 201, resp.text
