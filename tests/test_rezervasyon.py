"""
Faz 11 — masa rezervasyonu: uygunluk hesabı, ayarlar, oluşturma (EXCLUDE ile çift kayıt
engeli), onay/red/geldi/gelmedi, kullanıcı iptali, gelmeme engeli, zamanlayıcı, salonda
"rezerve" görünümü, masa silme koruması ve KVKK silmesi.
"""

import asyncio
import json
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from shared.config import BaseConfig
from shared.jwt_utils import create_access_token

TR = ZoneInfo("Europe/Istanbul")
SAATLER = {str(g): [["12:00", "23:00"]] for g in range(1, 8)}


# ---------------------------------------------------------------------------
# yardımcılar
# ---------------------------------------------------------------------------
def _bas(uid, role, isletme_id=None) -> dict:
    t = create_access_token(str(uid), role, BaseConfig, isletme_id=str(isletme_id) if isletme_id else None)
    return {"Authorization": f"Bearer {t}"}


def _gun(n=2) -> date:
    return datetime.now(TR).date() + timedelta(days=n)


def _an(gun: date, saat="19:00") -> datetime:
    h, m = map(int, saat.split(":"))
    return datetime.combine(gun, time(h, m), TR)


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


async def _kur(client, masalar=((4, "D1"),), otomatik=True, **ayar):
    """İşletme + alan + masalar + açılış saatleri + açık rezervasyon ayarı."""
    from services.business.db import get_pool
    pool = get_pool()
    bid = uuid4()
    await pool.execute(
        "INSERT INTO businesses (business_id, business_name, business_name_lower, city, district, address, "
        "latitude, longitude, location, opening_hours) VALUES ($1, 'Rez Lokanta', 'rez lokanta', '34', 'Kadıköy', "
        "'x', 41.0, 29.0, ST_MakePoint(29.0, 41.0)::geography, $2::jsonb)", bid, json.dumps(SAATLER))
    sahip = _bas(bid, "business")
    alan = (await client.post("/business-api/salon/alanlar", headers=sahip,
                              json={"ad": "1. kat", "manzara": "deniz"})).json()["alan_id"]
    ids = {}
    for i, (koltuk, ad) in enumerate(masalar):
        r = await client.post("/business-api/salon/masalar", headers=sahip,
                              json={"alan_id": alan, "ad": ad, "koltuk": koltuk, "x": i * 2, "y": 0})
        assert r.status_code == 201, r.text
        ids[ad] = r.json()["masa_id"]
    r = await client.put("/business-api/rezervasyon/ayar", headers=sahip,
                         json={"aktif": True, "otomatik_onay": otomatik, **ayar})
    assert r.status_code == 200, r.text
    return bid, sahip, ids


async def _rez(client, bid, uid=None, saat="19:00", kisi=2, gun=None, **ek):
    uid = uid or uuid4()
    return await client.post(f"/business-api/businesses/{bid}/rezervasyon", headers=_bas(uid, "user"),
                             json={"baslangic": _an(gun or _gun(), saat).isoformat(), "kisi": kisi,
                                   "ad": "Ayşe", **ek})


# ---------------------------------------------------------------------------
# saf hesap
# ---------------------------------------------------------------------------
def test_acilis_araliklari_gece_yarisi_ve_pazartesi():
    from services.business.repository.rezervasyon_repo import acilis_araliklari
    pzt = date(2026, 9, 28)                                      # Pazartesi → anahtar "1"
    a = acilis_araliklari({"1": [["18:00", "02:00"]]}, pzt)
    assert a[0][0].hour == 18 and a[0][1] - a[0][0] == timedelta(hours=8)
    assert acilis_araliklari({"2": [["12:00", "22:00"]]}, pzt) == []
    assert acilis_araliklari(None, pzt) == []


def test_slotlar_sigma_dolu_masa_ve_masa_secimi():
    from services.business.repository.rezervasyon_repo import VARSAYILAN_AYAR, slotlar
    gun = date(2030, 1, 7)
    ac = [(datetime.combine(gun, time(18), TR), datetime.combine(gun, time(21), TR))]
    ayar = {**VARSAYILAN_AYAR, "sure_dk": 90, "slot_dk": 30}
    m = lambda i, k, manz=False: {"masa_id": i, "ad": f"M{i}", "koltuk": k, "manzarali": manz, "alan_sira": 0}
    masalar = [m(1, 6), m(2, 2), m(3, 4, True)]
    simdi = datetime(2029, 12, 31, tzinfo=timezone.utc)
    s = slotlar(ac, ayar, masalar, {}, 2, simdi)
    assert [x["baslangic"].strftime("%H:%M") for x in s] == ["18:00", "18:30", "19:00", "19:30"]  # 19:30+90=21:00
    assert s[0]["oneri"]["masa_id"] == 2                          # en az boş koltuk bırakan
    assert slotlar(ac, ayar, masalar, {}, 2, simdi, manzara=True)[0]["oneri"]["masa_id"] == 3
    dolu = {2: [(ac[0][0], ac[0][0] + timedelta(minutes=90))]}
    s = slotlar(ac, ayar, masalar, dolu, 2, simdi)
    assert s[0]["oneri"]["masa_id"] == 3 and s[0]["masa_sayisi"] == 2
    assert slotlar(ac, ayar, masalar, {}, 7, simdi) == [] or all(not x["uygun"] for x in slotlar(ac, ayar, masalar, {}, 7, simdi))
    assert slotlar(ac, {**ayar, "max_kisi": 4}, masalar, {}, 5, simdi) == []
    # min_onceden: şu andan 1 saat içindeki slot sunulmaz
    yakin = datetime.combine(gun, time(18), TR) - timedelta(minutes=30)
    assert slotlar(ac, ayar, masalar, {}, 2, yakin)[0]["baslangic"].strftime("%H:%M") == "18:30"


# ---------------------------------------------------------------------------
# ayarlar ve yetki
# ---------------------------------------------------------------------------
async def test_ayar_on_kosullar_ve_yetki(business_client, monkeypatch):
    from services.business.db import get_pool
    pool = get_pool()
    bid = uuid4()
    await pool.execute(
        "INSERT INTO businesses (business_id, business_name, business_name_lower, city, district, address, "
        "latitude, longitude, location) VALUES ($1, 'Boş', 'boş', '34', 'x', 'x', 41, 29, ST_MakePoint(29, 41)::geography)", bid)
    sahip = _bas(bid, "business")
    r = await business_client.put("/business-api/rezervasyon/ayar", headers=sahip, json={"aktif": True})
    assert r.status_code == 409 and "masa" in r.json()["detail"]
    alan = (await business_client.post("/business-api/salon/alanlar", headers=sahip, json={"ad": "Z"})).json()["alan_id"]
    await business_client.post("/business-api/salon/masalar", headers=sahip,
                               json={"alan_id": alan, "ad": "M1", "koltuk": 4, "x": 0, "y": 0})
    r = await business_client.put("/business-api/rezervasyon/ayar", headers=sahip, json={"aktif": True})
    assert r.status_code == 409 and "açılış" in r.json()["detail"]
    await pool.execute("UPDATE businesses SET opening_hours = $2::jsonb WHERE business_id = $1", bid, json.dumps(SAATLER))
    r = await business_client.put("/business-api/rezervasyon/ayar", headers=sahip,
                                  json={"aktif": True, "sure_dk": 120, "slot_dk": 60})
    assert r.status_code == 200 and r.json()["sure_dk"] == 120 and r.json()["masa_sayisi"] == 1

    # çalışan: 'rezervasyon' yetkisiyle okur ama ayar yazamaz; yetkisizse okuyamaz
    cid = uuid4()
    await pool.execute("INSERT INTO calisanlar (calisan_id, business_id, ad, email, yetkiler) "
                       "VALUES ($1, $2, 'Ali', 'a@b.com', ARRAY['rezervasyon'])", cid, bid)
    cal = _bas(cid, "employee", isletme_id=bid)
    assert (await business_client.get("/business-api/rezervasyon/ayar", headers=cal)).status_code == 200
    assert (await business_client.put("/business-api/rezervasyon/ayar", headers=cal, json={"aktif": False})).status_code == 403
    await pool.execute("UPDATE calisanlar SET yetkiler = ARRAY['kayit'] WHERE calisan_id = $1", cid)
    from shared import cache
    await cache.delete(f"calisan:yetki:{cid}")
    assert (await business_client.get("/business-api/rezervasyonlar", headers=cal)).status_code == 403


# ---------------------------------------------------------------------------
# uygunluk + oluşturma
# ---------------------------------------------------------------------------
async def test_uygun_ve_otomatik_onay(business_client, pushlar):
    bid, sahip, ids = await _kur(business_client, masalar=((2, "D1"), (4, "D2")))
    r = await business_client.get(f"/business-api/businesses/{bid}/rezervasyon/uygun",
                                  params={"tarih": _gun().isoformat(), "kisi": 3})
    assert r.status_code == 200
    s = {x["baslangic"][11:16]: x for x in r.json()["slotlar"]}
    assert s["19:00"]["uygun"] and s["19:00"]["oneri"]["ad"] == "D2" and s["19:00"]["masa_sayisi"] == 1
    assert "21:30" in s and "22:00" not in s                      # 21:30 + 90 dk = 23:00

    r = await _rez(business_client, bid, kisi=3)
    assert r.status_code == 201, r.text
    assert r.json()["durum"] == "onayli" and r.json()["masa_ad"] == "D2"
    assert pushlar[-1]["recipient_id"] == str(bid) and pushlar[-1]["type"] == "push.rez_yeni"

    r = await business_client.get(f"/business-api/businesses/{bid}/rezervasyon/uygun",
                                  params={"tarih": _gun().isoformat(), "kisi": 3})
    s = {x["baslangic"][11:16]: x for x in r.json()["slotlar"]}
    assert not s["19:00"]["uygun"] and not s["20:00"]["uygun"] and s["20:30"]["uygun"]   # 19:00–20:30 dolu


async def test_olusturma_hatalari(business_client, pushlar):
    bid, sahip, ids = await _kur(business_client, max_kisi=4)
    assert (await _rez(business_client, bid, saat="19:10")).status_code == 409           # slot değil
    assert (await _rez(business_client, bid, kisi=5)).status_code == 409                  # max_kisi
    assert (await _rez(business_client, bid, saat="08:00")).status_code == 409             # kapalı
    r = await business_client.post(f"/business-api/businesses/{bid}/rezervasyon", headers=sahip,
                                   json={"baslangic": _an(_gun()).isoformat(), "kisi": 2, "ad": "x"})
    assert r.status_code == 403                                                           # işletme rezervasyon yapamaz
    await business_client.put("/business-api/rezervasyon/ayar", headers=sahip, json={"aktif": False})
    r = await business_client.get(f"/business-api/businesses/{bid}/rezervasyon/uygun",
                                  params={"tarih": _gun().isoformat()})
    assert r.json()["aktif"] is False and r.json()["slotlar"] == []
    assert (await _rez(business_client, bid)).status_code == 409


async def test_ayni_masaya_es_zamanli_iki_istek(business_client, pushlar):
    bid, _, _ = await _kur(business_client)                     # tek masa
    a, b = await asyncio.gather(_rez(business_client, bid), _rez(business_client, bid))
    kodlar = sorted([a.status_code, b.status_code])
    assert kodlar == [201, 409], (a.text, b.text)


async def test_aktif_sinir_ve_en_yakin(business_client, pushlar):
    bid, _, _ = await _kur(business_client, masalar=((4, "D1"), (4, "D2"), (4, "D3"), (4, "D4")))
    uid = uuid4()
    for saat in ("13:00", "15:00", "17:00"):
        assert (await _rez(business_client, bid, uid=uid, saat=saat)).status_code == 201
    r = await _rez(business_client, bid, uid=uid, saat="19:00")
    assert r.status_code == 409 and "3 aktif" in r.json()["detail"]
    r = await business_client.get(f"/business-api/businesses/{bid}/rezervasyon/uygun",
                                  params={"tarih": _gun().isoformat(), "kisi": 9})
    assert r.json()["slotlar"] == [] or not any(s["uygun"] for s in r.json()["slotlar"])


# ---------------------------------------------------------------------------
# işletme kararları + kullanıcı iptali
# ---------------------------------------------------------------------------
async def test_elle_onay_red_ve_liste(business_client, pushlar):
    bid, sahip, ids = await _kur(business_client, masalar=((4, "D1"), (4, "D2")), otomatik=False)
    uid = uuid4()
    r1 = (await _rez(business_client, bid, uid=uid, notu="doğum günü")).json()
    assert r1["durum"] == "bekliyor"
    r2 = (await _rez(business_client, bid, saat="20:00")).json()
    r = await business_client.post(f"/business-api/rezervasyonlar/{r1['rez_id']}/onayla", headers=sahip)
    assert r.status_code == 200 and r.json()["durum"] == "onayli"
    assert pushlar[-1]["recipient_id"] == str(uid) and "onaylandı" in pushlar[-1]["title"]
    r = await business_client.post(f"/business-api/rezervasyonlar/{r2['rez_id']}/reddet", headers=sahip)
    assert r.json()["durum"] == "reddedildi"
    assert (await business_client.post(f"/business-api/rezervasyonlar/{r2['rez_id']}/onayla",
                                       headers=sahip)).status_code == 409
    r = await business_client.post(f"/business-api/rezervasyonlar/{r1['rez_id']}/gelmedi", headers=sahip)
    assert r.status_code == 409                                       # başlangıç gelmeden "gelmedi" olmaz

    liste = (await business_client.get("/business-api/rezervasyonlar", headers=sahip,
                                       params={"gun": _gun().isoformat()})).json()
    assert liste["toplam"] == 1 and liste["bekliyor"] == 0 and len(liste["rezervasyonlar"]) == 2
    assert liste["rezervasyonlar"][0]["notu"] == "doğum günü"

    r = await business_client.patch(f"/business-api/rezervasyonlar/{r1['rez_id']}", headers=sahip,
                                    json={"masa_id": ids["D2"]})
    assert r.status_code == 200 and r.json()["masa_ad"] == "D2"


async def test_kullanici_iptal_ve_sure(business_client, pushlar):
    bid, sahip, _ = await _kur(business_client, masalar=((4, "D1"), (4, "D2")), iptal_son_dk=2880)
    uid = uuid4()
    r = (await _rez(business_client, bid, uid=uid, gun=_gun(1))).json()      # < 48 saat sonra
    d = await business_client.delete(f"/business-api/rezervasyonlarim/{r['rez_id']}", headers=_bas(uid, "user"))
    assert d.status_code == 409 and "iptal süresi" in d.json()["detail"]
    await business_client.put("/business-api/rezervasyon/ayar", headers=sahip, json={"iptal_son_dk": 60})
    d = await business_client.delete(f"/business-api/rezervasyonlarim/{r['rez_id']}", headers=_bas(uid, "user"))
    assert d.status_code == 200 and d.json()["durum"] == "iptal"
    assert pushlar[-1]["type"] == "push.rez_iptal" and pushlar[-1]["recipient_id"] == str(bid)
    # başkasının rezervasyonu görünmez / iptal edilemez
    r2 = (await _rez(business_client, bid, saat="20:00")).json()
    assert (await business_client.delete(f"/business-api/rezervasyonlarim/{r2['rez_id']}",
                                         headers=_bas(uuid4(), "user"))).status_code == 404
    liste = (await business_client.get("/business-api/rezervasyonlarim", headers=_bas(uid, "user"))).json()
    assert [x["durum"] for x in liste] == ["iptal"]


async def test_gelmeme_engeli(business_client, pushlar):
    from services.business.db import get_pool
    bid, _, ids = await _kur(business_client)
    uid = uuid4()
    simdi = datetime.now(timezone.utc)
    for i in range(3):
        b = simdi - timedelta(days=5 + i * 3)
        await get_pool().execute(
            "INSERT INTO rezervasyonlar (business_id, masa_id, user_id, ad, kisi, zaman, durum) "
            "VALUES ($1, $2, $3, 'x', 2, tstzrange($4, $5), 'gelmedi')",
            bid, UUID(ids["D1"]), uid, b, b + timedelta(minutes=90))
    r = await _rez(business_client, bid, uid=uid)
    assert r.status_code == 403 and "gelmedin" in r.json()["detail"]
    assert (await _rez(business_client, bid)).status_code == 201          # başka kullanıcı etkilenmez


# ---------------------------------------------------------------------------
# salon entegrasyonu, masa silme, zamanlayıcı, KVKK
# ---------------------------------------------------------------------------
async def test_salonda_rezerve_ve_geldi(business_client, pushlar):
    from services.business.db import get_pool
    bid, sahip, ids = await _kur(business_client)
    uid = uuid4()
    b = datetime.now(timezone.utc) + timedelta(minutes=20)
    rez_id = await get_pool().fetchval(
        "INSERT INTO rezervasyonlar (business_id, masa_id, user_id, ad, kisi, zaman, durum) "
        "VALUES ($1, $2, $3, 'Ece', 3, tstzrange($4, $5), 'onayli') RETURNING rez_id",
        bid, UUID(ids["D1"]), uid, b, b + timedelta(minutes=90))
    d = (await business_client.get(f"/business-api/businesses/{bid}/doluluk")).json()
    masa = d["masalar"][0]
    assert masa["durum"] == "rezerve" and masa["rezerve_saat"] is not None

    r = await business_client.post(f"/business-api/rezervasyonlar/{rez_id}/geldi", headers=sahip)
    assert r.status_code == 200 and r.json()["durum"] == "geldi"
    d = (await business_client.get(f"/business-api/businesses/{bid}/doluluk")).json()
    assert d["masalar"][0]["durum"] == "dolu" and d["masalar"][0]["dolu_koltuk"] == 3


async def test_masa_silme_korumasi(business_client, pushlar):
    bid, sahip, ids = await _kur(business_client, masalar=((4, "D1"), (4, "D2")))
    await _rez(business_client, bid)
    rez_masa = [k for k, v in ids.items()]
    silinen = [(await business_client.delete(f"/business-api/salon/masalar/{v}", headers=sahip)).status_code
               for v in ids.values()]
    assert sorted(silinen) == [204, 409]


async def test_zamanlayici_hatirlatma_ve_sure(business_client, pushlar, internal_headers):
    from services.business.db import get_pool
    bid, sahip, ids = await _kur(business_client, masalar=((4, "D1"), (4, "D2")), otomatik=False)
    uid = uuid4()
    r = (await _rez(business_client, bid, uid=uid)).json()
    yol = "/business-api/internal/rezervasyon/zamanlayici"
    # bekliyor + başlamamış: 'sure' no-op
    assert (await business_client.post(yol, params={"uye": f"sure:{r['rez_id']}"}, headers=internal_headers)).json() == {"islendi": False}
    # başlangıcı geçmiş gibi yap → süresi doldu + kullanıcıya push
    await get_pool().execute("UPDATE rezervasyonlar SET zaman = tstzrange(now() - interval '5 min', now() + interval '85 min') "
                             "WHERE rez_id = $1", UUID(r["rez_id"]))
    x = await business_client.post(yol, params={"uye": f"sure:{r['rez_id']}"}, headers=internal_headers)
    assert x.json() == {"islendi": True}
    durum = await get_pool().fetchval("SELECT durum FROM rezervasyonlar WHERE rez_id = $1", UUID(r["rez_id"]))
    assert durum == "suresi_doldu" and pushlar[-1]["recipient_id"] == str(uid)

    r2 = (await _rez(business_client, bid, uid=uid, saat="20:00")).json()
    await business_client.post(f"/business-api/rezervasyonlar/{r2['rez_id']}/onayla", headers=sahip)
    x = await business_client.post(yol, params={"uye": f"hatirlatma:{r2['rez_id']}"}, headers=internal_headers)
    assert x.json() == {"islendi": True} and pushlar[-1]["type"] == "push.rez_hatirlatma"
    assert (await business_client.post(yol, params={"uye": "bozuk"}, headers=internal_headers)).status_code == 200
    assert (await business_client.post(yol, params={"uye": "x"})).status_code in (401, 403)


async def test_kvkk_silme_rezervasyonlari_kaldirir(business_client, pushlar, internal_headers):
    from services.business.db import get_pool
    bid, _, _ = await _kur(business_client)
    uid = uuid4()
    assert (await _rez(business_client, bid, uid=uid)).status_code == 201
    r = await business_client.delete(f"/business-api/internal/businesses/{uid}", headers=internal_headers)
    assert r.status_code == 204
    assert await get_pool().fetchval("SELECT count(*) FROM rezervasyonlar WHERE user_id = $1", uid) == 0
