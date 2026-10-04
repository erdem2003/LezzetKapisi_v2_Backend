"""
Faz 12 — "Nerede yesek?" grup kararı: yalnız arkadaş daveti, üye/aday/açık karar sınırları,
çoklu onay sayımı, kazanan kuralı (eşitlikte puan), herkes oy verince kapanma, kuran kapatma
ve iptali, süre dolunca iç uç + worker, tembel kapanma, sohbete karar kartı, push'lar,
KVKK silmesi; business tarafında iç `karar/ozet` ucu ve nearby `rezervasyon=true` filtresi.

`business_client.karar_ozeti` monkeypatch'lenir: business servisi message testinde ayakta
değil. Business ucunun kendisi ayrı testlerde business_client ile sınanır.
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import redis.asyncio as redis

from services.message.repository.karar_repo import kazanan_sec

A, B, C = str(uuid4()), str(uuid4()), str(uuid4())
I1, I2, I3 = str(uuid4()), str(uuid4()), str(uuid4())


@pytest.fixture
def isletmeler(monkeypatch):
    """Sahte işletme özeti. Puanlar test içinde değiştirilebilir (eşitlik kuralı)."""
    from services.message import business_client
    veri = {b: {"business_id": b, "business_name": f"Lokanta {i}", "display_star": 4.0,
                "rezervasyon_aktif": i == 1, "doluluk": None}
            for i, b in enumerate((I1, I2, I3), start=1)}

    async def sahte(ids):
        return {str(b): veri[str(b)] for b in ids if str(b) in veri}

    monkeypatch.setattr(business_client, "karar_ozeti", sahte)
    return veri


@pytest.fixture
def pushlar(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(stream, fields, **kw):
        if stream == eb.STREAM_PUSH:
            kutu.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte)
    return kutu


@pytest_asyncio.fixture
async def kuyruk():
    """Zamanlayıcı ZSET'i için gerçek test Redis'i (message_client lifespan'i açmıyor)."""
    from shared import event_bus as eb
    from services.message.config import settings
    await eb.init_queue(settings.redis_queue_url)
    r = redis.from_url(os.environ["REDIS_QUEUE_URL"], decode_responses=True)
    yield r
    await r.aclose()
    await eb.close_queue()


async def _arkadas(client, auth_header, a, b):
    rid = (await client.post("/message-api/friends/requests", json={"to_user": b},
                             headers=auth_header(a, role="user"))).json()["request_id"]
    await client.post(f"/message-api/friends/requests/{rid}/accept", headers=auth_header(b, role="user"))


async def _kur(client, auth_header, uyeler=(B,), adaylar=(I1, I2), kuran=A, **ek):
    return await client.post("/message-api/kararlar", headers=auth_header(kuran, role="user"),
                             json={"baslik": "Cuma akşamı", "uye_idler": list(uyeler),
                                   "business_idler": list(adaylar), **ek})


async def _oy(client, auth_header, uid, kid, adaylar):
    return await client.put(f"/message-api/kararlar/{kid}/oylarim", headers=auth_header(uid, role="user"),
                            json={"business_idler": list(adaylar)})


# ---------------------------------------------------------------------------
# saf kural
# ---------------------------------------------------------------------------
def test_kazanan_en_cok_onay_esitlikte_puan_sonra_ilk_eklenen():
    t = datetime.now(timezone.utc)
    x, y, z = uuid4(), uuid4(), uuid4()
    adaylar = [{"business_id": x, "onay": 2, "created_at": t},
               {"business_id": y, "onay": 2, "created_at": t + timedelta(seconds=1)},
               {"business_id": z, "onay": 1, "created_at": t}]
    assert kazanan_sec(adaylar, {str(x): 4.1, str(y): 4.6}) == y          # eşitlikte puan
    assert kazanan_sec(adaylar, {str(x): None, str(y): None}) == x        # o da eşitse önce eklenen
    assert kazanan_sec(adaylar[2:], {}) == z
    assert kazanan_sec([], {}) is None


# ---------------------------------------------------------------------------
# kurma: arkadaşlık + sınırlar + kart + push
# ---------------------------------------------------------------------------
async def test_yalniz_arkadas_davet_edilir_ve_kart_ile_push_gider(
        message_client, auth_header, isletmeler, pushlar):
    r = await _kur(message_client, auth_header)
    assert r.status_code == 403

    await _arkadas(message_client, auth_header, A, B)
    pushlar.clear()
    r = await _kur(message_client, auth_header)
    assert r.status_code == 201, r.text
    k = r.json()
    assert k["durum"] == "acik" and k["ben_kuran"] and len(k["uyeler"]) == 2
    assert {a["ozet"]["business_name"] for a in k["adaylar"]} == {"Lokanta 1", "Lokanta 2"}

    davet = [p for p in pushlar if p["type"] == "push.karar_davet"]
    assert [p["recipient_id"] for p in davet] == [B] and davet[0]["karar_id"] == k["karar_id"]

    # B'nin birebir sohbetine karar kartı düştü
    sohbetler = (await message_client.get("/message-api/conversations",
                                          headers=auth_header(B, role="user"))).json()
    assert sohbetler[0]["last_kind"] == "karar_card"
    mesajlar = (await message_client.get(f"/message-api/conversations/{sohbetler[0]['conversation_id']}/messages",
                                         headers=auth_header(B, role="user"))).json()
    assert mesajlar[-1]["kind"] == "karar_card" and mesajlar[-1]["ref_id"] == k["karar_id"]


async def test_sinirlar(message_client, auth_header, isletmeler, pushlar):
    await _arkadas(message_client, auth_header, A, B)
    assert (await _kur(message_client, auth_header, adaylar=(I1,))).status_code == 422
    assert (await _kur(message_client, auth_header, adaylar=(I1, str(uuid4())))).status_code == 422
    assert (await _kur(message_client, auth_header, sure_dk=10)).status_code == 422
    for _ in range(3):
        assert (await _kur(message_client, auth_header)).status_code == 201
    r = await _kur(message_client, auth_header)
    assert r.status_code == 409 and "3" in r.json()["detail"]


async def test_kullanici_karar_karti_mesaji_gonderemez(message_client, auth_header, isletmeler):
    await _arkadas(message_client, auth_header, A, B)
    conv = (await message_client.post("/message-api/conversations", json={"other_user_id": B},
                                      headers=auth_header(A, role="user"))).json()["conversation_id"]
    r = await message_client.post(f"/message-api/conversations/{conv}/messages",
                                  headers=auth_header(A, role="user"),
                                  json={"body": "x", "kind": "karar_card", "ref_id": str(uuid4())})
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# oylama
# ---------------------------------------------------------------------------
async def test_coklu_onay_uye_olmayan_goremez_ve_herkes_oy_verince_kapanir(
        message_client, auth_header, isletmeler, pushlar):
    await _arkadas(message_client, auth_header, A, B)
    await _arkadas(message_client, auth_header, A, C)
    kid = (await _kur(message_client, auth_header, uyeler=(B, C))).json()["karar_id"]

    yabanci = str(uuid4())
    assert (await message_client.get(f"/message-api/kararlar/{kid}",
                                     headers=auth_header(yabanci, role="user"))).status_code == 404
    assert (await _oy(message_client, auth_header, yabanci, kid, [I1])).status_code == 404
    assert (await _oy(message_client, auth_header, A, kid, [I3])).status_code == 422   # aday değil

    r = await _oy(message_client, auth_header, A, kid, [I1, I2])
    assert r.status_code == 200 and r.json()["oy_verdim"]
    onay = {a["business_id"]: a["onay"] for a in r.json()["adaylar"]}
    assert onay == {I1: 1, I2: 1}
    # oy değiştirilebilir: A artık yalnız I2
    r = await _oy(message_client, auth_header, A, kid, [I2])
    assert {a["business_id"]: a["onay"] for a in r.json()["adaylar"]} == {I1: 0, I2: 1}

    await _oy(message_client, auth_header, B, kid, [I1, I2])
    pushlar.clear()
    r = await _oy(message_client, auth_header, C, kid, [])        # "hiçbiri olmaz" da oydur
    k = r.json()
    assert k["durum"] == "kapandi" and k["kazanan_business_id"] == I2 and k["kazanan_onay"] == 2
    assert k["kazanan"]["business_name"] == "Lokanta 2"
    sonuc = [p for p in pushlar if p["type"] == "push.karar_sonuc"]
    assert sorted(p["recipient_id"] for p in sonuc) == sorted([A, B, C])
    assert "Lokanta 2" in sonuc[0]["body"]
    # kapandıktan sonra oy yok
    assert (await _oy(message_client, auth_header, A, kid, [I1])).status_code == 409


async def test_esitlikte_puani_yuksek_kazanir_ve_kuran_kapatir(
        message_client, auth_header, isletmeler, pushlar):
    isletmeler[I1]["display_star"] = 3.9
    isletmeler[I2]["display_star"] = 4.7
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    await _oy(message_client, auth_header, A, kid, [I1, I2])

    assert (await message_client.post(f"/message-api/kararlar/{kid}/kapat",
                                      headers=auth_header(B, role="user"))).status_code == 403
    r = await message_client.post(f"/message-api/kararlar/{kid}/kapat", headers=auth_header(A, role="user"))
    assert r.status_code == 200 and r.json()["kazanan_business_id"] == I2
    assert (await message_client.post(f"/message-api/kararlar/{kid}/kapat",
                                      headers=auth_header(A, role="user"))).status_code == 409


async def test_esitlik_bozulmazsa_ilk_eklenen_kazanir(message_client, auth_header, isletmeler, pushlar):
    """Aynı transaction'da eklenen adaylar da sıralı zaman alır (clock_timestamp)."""
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header, adaylar=(I2, I1))).json()["karar_id"]
    r = await message_client.post(f"/message-api/kararlar/{kid}/kapat", headers=auth_header(A, role="user"))
    assert r.json()["kazanan_business_id"] == I2        # onay 0-0, puan eşit → ilk sıradaki


async def test_aday_ekleme(message_client, auth_header, isletmeler, pushlar):
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    yol = f"/message-api/kararlar/{kid}/adaylar"
    r = await message_client.post(yol, headers=auth_header(B, role="user"), json={"business_id": I3})
    assert r.status_code == 201 and len(r.json()["adaylar"]) == 3
    assert (await message_client.post(yol, headers=auth_header(B, role="user"),
                                      json={"business_id": I3})).status_code == 409
    assert (await message_client.post(yol, headers=auth_header(B, role="user"),
                                      json={"business_id": str(uuid4())})).status_code == 422


async def test_iptal_yalniz_kuran(message_client, auth_header, isletmeler, pushlar):
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    assert (await message_client.delete(f"/message-api/kararlar/{kid}",
                                        headers=auth_header(B, role="user"))).status_code == 404
    assert (await message_client.delete(f"/message-api/kararlar/{kid}",
                                        headers=auth_header(A, role="user"))).status_code == 204
    liste = (await message_client.get("/message-api/kararlar", headers=auth_header(B, role="user"))).json()
    assert liste[0]["durum"] == "iptal"


# ---------------------------------------------------------------------------
# süre dolması: zamanlayıcı + iç uç + worker + tembel kapanma
# ---------------------------------------------------------------------------
async def _suresini_bitir(kid):
    from services.message.db import get_pool
    await get_pool().execute("UPDATE kararlar SET bitis_at = now() - interval '1 minute' WHERE karar_id = $1",
                             UUID(kid))


async def test_sure_dolunca_worker_kapatir(message_client, auth_header, isletmeler, pushlar, kuyruk):
    from shared.event_bus import KARAR_ZAMANLAYICI_KEY
    from workers.cekilis_worker.worker import karar_tick

    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    assert await kuyruk.zscore(KARAR_ZAMANLAYICI_KEY, kid) is not None
    await _oy(message_client, auth_header, A, kid, [I1])

    await _suresini_bitir(kid)
    await kuyruk.zadd(KARAR_ZAMANLAYICI_KEY, {kid: 0})
    await karar_tick(kuyruk, message_client)

    assert await kuyruk.zscore(KARAR_ZAMANLAYICI_KEY, kid) is None
    k = (await message_client.get(f"/message-api/kararlar/{kid}", headers=auth_header(B, role="user"))).json()
    assert k["durum"] == "kapandi" and k["kazanan_business_id"] == I1


async def test_ic_uc_idempotent_ve_tembel_kapanma(
        message_client, auth_header, isletmeler, pushlar, internal_headers):
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    yol = f"/message-api/internal/karar/zamanlayici?karar_id={kid}"
    # süresi dolmamış karar kapanmaz
    assert (await message_client.post(yol, headers=internal_headers)).json() == {"kapandi": False}
    assert (await message_client.post(yol)).status_code in (401, 403)

    await _suresini_bitir(kid)
    # worker hiç çalışmasa da okuma sonucu çıkarır
    liste = (await message_client.get("/message-api/kararlar", headers=auth_header(A, role="user"))).json()
    assert liste[0]["durum"] == "kapandi" and liste[0]["kazanan_adi"] == "Lokanta 1"
    assert (await message_client.post(yol, headers=internal_headers)).json() == {"kapandi": False}
    assert (await _oy(message_client, auth_header, B, kid, [I1])).status_code == 409


# ---------------------------------------------------------------------------
# KVKK
# ---------------------------------------------------------------------------
async def test_hesap_silme_uyelik_ve_oylari_kaldirir(
        message_client, auth_header, isletmeler, pushlar, internal_headers):
    from services.message.db import get_pool
    await _arkadas(message_client, auth_header, A, B)
    kid = (await _kur(message_client, auth_header)).json()["karar_id"]
    await _oy(message_client, auth_header, B, kid, [I1])

    r = await message_client.delete(f"/message-api/internal/accounts/{A}", headers=internal_headers)
    assert r.status_code == 204
    pool = get_pool()
    assert await pool.fetchval("SELECT durum FROM kararlar WHERE karar_id = $1", UUID(kid)) == "iptal"
    assert await pool.fetchval("SELECT count(*) FROM karar_uyeler WHERE user_id = $1", UUID(A)) == 0

    await message_client.delete(f"/message-api/internal/accounts/{B}", headers=internal_headers)
    assert await pool.fetchval("SELECT count(*) FROM karar_oylar WHERE user_id = $1", UUID(B)) == 0


# ---------------------------------------------------------------------------
# business: iç özet ucu + nearby rezervasyon filtresi
# ---------------------------------------------------------------------------
async def _isletme(pool, ad, lat=41.0, lng=29.0, rez=False):
    bid = uuid4()
    await pool.execute(
        "INSERT INTO businesses (business_id, business_name, business_name_lower, city, district, address, "
        "latitude, longitude, location, price_level) VALUES ($1, $2, lower($2), '34', 'Kadıköy', 'x', "
        "$3, $4, ST_MakePoint($4, $3)::geography, 2)", bid, ad, lat, lng)
    if rez:
        await pool.execute("INSERT INTO rezervasyon_ayar (business_id, aktif) VALUES ($1, true)", bid)
    return bid


async def test_business_karar_ozeti_ve_nearby_rezervasyon_filtresi(business_client, auth_header, internal_headers):
    from services.business.db import get_pool
    pool = get_pool()
    acik = await _isletme(pool, "Rezli", rez=True)
    kapali = await _isletme(pool, "Rezsiz")

    r = await business_client.get("/business-api/internal/karar/ozet",
                                  params={"ids": f"{acik},{kapali},{uuid4()}"}, headers=internal_headers)
    assert r.status_code == 200, r.text
    ozet = {x["business_id"]: x for x in r.json()}
    assert set(ozet) == {str(acik), str(kapali)}
    assert ozet[str(acik)]["rezervasyon_aktif"] and not ozet[str(kapali)]["rezervasyon_aktif"]
    assert ozet[str(acik)]["business_name"] == "Rezli" and ozet[str(acik)]["display_star_source"] == "none"
    assert (await business_client.get("/business-api/internal/karar/ozet", params={"ids": "x"},
                                      headers=internal_headers)).status_code == 422
    assert (await business_client.get("/business-api/internal/karar/ozet",
                                      params={"ids": str(acik)})).status_code in (401, 403)

    uid = uuid4()
    yakin = {"lat": 41.0, "lng": 29.0, "radius_m": 1000}
    hepsi = (await business_client.get("/business-api/nearby", params=yakin,
                                       headers=auth_header(uid, role="user"))).json()
    assert {x["business_id"] for x in hepsi} >= {str(acik), str(kapali)}
    rezli = (await business_client.get("/business-api/nearby", params={**yakin, "rezervasyon": "true"},
                                       headers=auth_header(uid, role="user"))).json()
    assert [x["business_id"] for x in rezli] == [str(acik)]
