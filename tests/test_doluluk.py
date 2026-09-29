"""
Faz 10 · F2–F6 — çalışanlar, anlık doluluk, salon, haber ver, rapor, popüler saatler.

Auth iç çağrıları taklit edilir (business testi kendi yetki/iş mantığını sınar; auth tarafı
tests/test_calisan_auth.py'de). Çalışan token'ı gerçek imzayla, `biz` claim'iyle üretilir.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import pytest

from shared.config import BaseConfig
from shared.jwt_utils import create_access_token


# ---------------------------------------------------------------------------
# yardımcılar
# ---------------------------------------------------------------------------
async def _isletme(pool, ad="Doluluk Lokantası", lat=41.0, lng=29.0) -> UUID:
    bid = uuid4()
    await pool.execute(
        "INSERT INTO businesses (business_id, business_name, business_name_lower, city, district, "
        "address, latitude, longitude, location) VALUES ($1, $2, lower($2), '34', 'Kadıköy', 'x', "
        "$3, $4, ST_MakePoint($4, $3)::geography)", bid, ad, lat, lng)
    return bid


def _bas(uid, role, isletme_id=None, sd=False) -> dict:
    t = create_access_token(str(uid), role, BaseConfig, isletme_id=str(isletme_id) if isletme_id else None,
                            sifre_degismeli=sd)
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture
def sahte_auth(monkeypatch):
    """auth iç uçlarını taklit eder; çağrıları kaydeder. `durum` ile hata senaryosu kurulur."""
    from services.business.routers import doluluk as mod
    kayit = {"cagrilar": [], "durum": {}}

    async def sahte(method, yol, **kw):
        kayit["cagrilar"].append((method, yol))
        kod = kayit["durum"].get((method, yol.split("/")[3] if yol.count("/") > 3 else yol))
        if method == "POST" and yol == "/auth/internal/calisan":
            if kod:
                return httpx.Response(kod, json={})
            return httpx.Response(201, json={"id": str(uuid4())})
        return httpx.Response(kod or 204)

    monkeypatch.setattr(mod, "_auth", sahte)
    return kayit


@pytest.fixture
def push_kutusu(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(stream, fields, **kw):
        if fields.get("type") == eb.EVENT_PUSH_DOLULUK_SAKIN:
            kutu.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte)
    return kutu


async def _calisan(client, bid, yetkiler=("kayit",)) -> str:
    r = await client.post("/business-api/calisanlar", headers=_bas(bid, "business"),
                          json={"ad": "Ali", "email": f"{uuid4().hex[:6]}@ornek.com",
                                "sifre": "gecici1", "yetkiler": list(yetkiler)})
    assert r.status_code == 201, r.text
    return r.json()["calisan_id"]


# ---------------------------------------------------------------------------
# saf hesap
# ---------------------------------------------------------------------------
def test_hesapla_oran_ve_bekleme():
    from services.business.repository.doluluk_repo import hesapla
    simdi = datetime.now(timezone.utc)
    anlik = {"iceride": 0, "kuyruk": 0, "kapasite_elle": None, "guncellendi_at": simdi}
    assert hesapla(anlik, [], None)["oran"] is None                        # kapasite yok

    anlik = {**anlik, "kapasite_elle": 20, "iceride": 10}
    assert hesapla(anlik, [], None)["oran"] == 0.5

    masa = lambda d, k, dk: {"koltuk": k, "dolu_koltuk": dk, "durum": d}
    masalar = [masa("dolu", 4, 4), masa("dolu", 4, 2), masa("bos", 4, 0), masa("bos", 4, 0)]
    # Sayaç masadakilerden az → oran dolu koltuktan (6/16).
    h = hesapla({**anlik, "iceride": 3, "kuyruk": 0}, masalar, None)
    assert h["oran"] == 0.375 and h["kapasite"] == 16 and h["tahmini_bekleme_dk"] == 0
    # Sayaç masaya atanmamış kişileri de sayar (10 içeride, 6 oturuyor): ekranda "10/16 kişi"
    # yazarken oran da 10/16 olmalı — eskiden 6/16 idi, "2/51 kişi · %0" çelişkisi buradan.
    h = hesapla({**anlik, "kuyruk": 0}, masalar, None)
    assert h["oran"] == 0.625 and h["iceride"] == 10
    # Kapasiteyi aşan sayaç %100'de durur.
    assert hesapla({**anlik, "iceride": 40, "kuyruk": 0}, masalar, None)["oran"] == 1.0
    # 9 kişi kuyruk, grup ort. 3 kişi → 3 grup; 2 boş masa → 1 grup bekler; 45 dk / 4 masa → 12 dk
    h = hesapla({**anlik, "kuyruk": 9}, masalar, None)
    assert h["tahmini_bekleme_dk"] == 12 and h["tahmin_kaynagi"] == "varsayilan"
    h = hesapla({**anlik, "kuyruk": 9}, masalar, 60.0)
    assert h["tahmini_bekleme_dk"] == 15 and h["tahmin_kaynagi"] == "gecmis"
    eski = hesapla({**anlik, "guncellendi_at": simdi - timedelta(hours=2)}, [], None)
    assert eski["eski_mi"] is True


# ---------------------------------------------------------------------------
# çalışanlar + yetki
# ---------------------------------------------------------------------------
async def test_calisan_yonetimi_ve_yetki(business_client, sahte_auth):
    from services.business.db import get_pool
    bid = await _isletme(get_pool())
    cid = await _calisan(business_client, bid, ["kayit"])

    r = await business_client.get("/business-api/calisanlar", headers=_bas(bid, "business"))
    assert [c["calisan_id"] for c in r.json()] == [cid]

    # geçici şifreyle (sd) hiçbir işletme ucu çalışmaz
    r = await business_client.post("/business-api/doluluk/olay", headers=_bas(cid, "employee", bid, sd=True),
                                   json={"tur": "giris"})
    assert r.status_code == 403
    # ama karşılama için `ben` geçici şifreyle de okunur
    r = await business_client.get("/business-api/calisan/ben", headers=_bas(cid, "employee", bid, sd=True))
    assert r.status_code == 200 and r.json()["ad"] == "Ali"
    calisan = _bas(cid, "employee", bid)
    r = await business_client.post("/business-api/doluluk/olay", headers=calisan, json={"tur": "giris", "adet": 2})
    assert r.status_code == 200 and r.json()["iceride"] == 2
    # rapor yetkisi yok → 403; verilince 200 (yeni token gerekmeden)
    assert (await business_client.get("/business-api/doluluk/rapor", headers=calisan)).status_code == 403
    r = await business_client.patch(f"/business-api/calisanlar/{cid}", headers=_bas(bid, "business"),
                                    json={"yetkiler": ["kayit", "rapor"]})
    assert r.status_code == 200
    assert (await business_client.get("/business-api/doluluk/rapor", headers=calisan)).status_code == 200

    r = await business_client.get("/business-api/calisan/ben", headers=calisan)
    assert r.json()["sahip"] is False and r.json()["ad"] == "Ali" and r.json()["isletme_adi"] == "Doluluk Lokantası"

    # çalışan çalışan yönetemez
    r = await business_client.get("/business-api/calisanlar", headers=calisan)
    assert r.status_code == 403

    # başka işletmenin token'ıyla bu çalışan kimliği kullanılamaz
    baska = await _isletme(get_pool(), "Başka")
    r = await business_client.post("/business-api/doluluk/olay", headers=_bas(cid, "employee", baska),
                                   json={"tur": "giris"})
    assert r.status_code == 403

    # silme: auth ulaşılamazsa hiçbir şey silinmez
    sahte_auth["durum"][("DELETE", "calisan")] = 503
    r = await business_client.delete(f"/business-api/calisanlar/{cid}", headers=_bas(bid, "business"))
    assert r.status_code == 503
    sahte_auth["durum"].clear()
    r = await business_client.delete(f"/business-api/calisanlar/{cid}", headers=_bas(bid, "business"))
    assert r.status_code == 204
    r = await business_client.post("/business-api/doluluk/olay", headers=calisan, json={"tur": "giris"})
    assert r.status_code == 403


async def test_calisan_olusturma_hatalari(business_client, sahte_auth):
    from services.business.db import get_pool
    # profil yoksa 409
    r = await business_client.post("/business-api/calisanlar", headers=_bas(uuid4(), "business"),
                                   json={"ad": "A", "email": "a@ornek.com", "sifre": "gecici1"})
    assert r.status_code == 409
    bid = await _isletme(get_pool())
    sahte_auth["durum"][("POST", "/auth/internal/calisan")] = 409
    r = await business_client.post("/business-api/calisanlar", headers=_bas(bid, "business"),
                                   json={"ad": "A", "email": "a@ornek.com", "sifre": "gecici1"})
    assert r.status_code == 409 and "e-posta" in r.json()["detail"]


# ---------------------------------------------------------------------------
# sayaçlar, kapasite, gün sıfırlama, herkese açık okuma
# ---------------------------------------------------------------------------
async def test_sayac_kapasite_ve_herkese_acik(business_client):
    from services.business.db import get_pool
    pool = get_pool()
    bid = await _isletme(pool)
    sahip = _bas(bid, "business")

    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk")      # girişsiz
    assert r.status_code == 200 and r.json()["oran"] is None and r.json()["eski_mi"] is True

    await business_client.put("/business-api/doluluk/kapasite", headers=sahip, json={"kapasite": 10})
    for tur, adet in [("giris", 7), ("cikis", 2), ("kuyruk_ekle", 3), ("siparis", 4)]:
        r = await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": tur, "adet": adet})
    d = r.json()
    assert d["iceride"] == 5 and d["oran"] == 0.5 and d["kuyruk"] == 3 and d["eski_mi"] is False
    r = await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "cikis", "adet": 50})
    assert r.json()["iceride"] == 0                                          # asla eksi değil

    # dün kalan sayaçlar bugün sıfırdan başlar
    await pool.execute("UPDATE doluluk_anlik SET iceride = 9, kuyruk = 2, gun = gun - 1 WHERE business_id = $1", bid)
    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk")
    # 5 sn cache olabilir; cache testte kapalı değilse bile sıfırlama sonraki okumada görünür
    r = await business_client.get("/business-api/salon", headers=sahip)
    assert r.json()["iceride"] == 0 and r.json()["kuyruk"] == 0

    assert (await business_client.get(f"/business-api/businesses/{uuid4()}/doluluk")).status_code == 404


# ---------------------------------------------------------------------------
# salon
# ---------------------------------------------------------------------------
async def test_salon_masalar(business_client, sahte_auth):
    from services.business.db import get_pool
    pool = get_pool()
    bid = await _isletme(pool)
    sahip = _bas(bid, "business")
    alan = (await business_client.post("/business-api/salon/alanlar", headers=sahip,
                                       json={"ad": "Zemin"})).json()["alan_id"]
    m1 = (await business_client.post("/business-api/salon/masalar", headers=sahip,
                                     json={"alan_id": alan, "ad": "M1", "koltuk": 4, "x": 0, "y": 0})).json()
    await business_client.post("/business-api/salon/masalar", headers=sahip,
                               json={"alan_id": alan, "ad": "M2", "koltuk": 4, "x": 2, "y": 0, "sekil": "yuvarlak"})
    r = await business_client.post("/business-api/salon/masalar", headers=sahip,
                                   json={"alan_id": alan, "ad": "M3", "koltuk": 2, "x": 0, "y": 0})
    assert r.status_code == 409                                              # aynı hücre

    # yalnız masa_durum yetkili çalışan: durum değiştirir ama düzen değiştiremez
    cid = await _calisan(business_client, bid, ["masa_durum"])
    calisan = _bas(cid, "employee", bid)
    r = await business_client.put(f"/business-api/salon/masalar/{m1['masa_id']}/durum", headers=calisan,
                                  json={"durum": "dolu", "dolu_koltuk": 2})
    assert r.status_code == 200 and r.json()["oran"] == 0.25 and r.json()["iceride"] == 2
    r = await business_client.patch(f"/business-api/salon/masalar/{m1['masa_id']}", headers=calisan,
                                    json={"koltuk": 6})
    assert r.status_code == 403

    # koltuk azaltılınca dolu koltuk kırpılır
    r = await business_client.patch(f"/business-api/salon/masalar/{m1['masa_id']}", headers=sahip,
                                    json={"koltuk": 1})
    assert r.json()["dolu_koltuk"] == 1

    # herkese açık: masalar da görünür
    await pool.execute("SELECT 1")
    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk")
    assert r.json()["masa_sayisi"] == 2 and len(r.json()["masalar"]) == 2

    # masa boşalınca kalma süresi kaydedilir (akıllı bekleme öğrenir)
    await pool.execute("UPDATE salon_masalar SET durum_degisti_at = now() - interval '50 minutes' "
                       "WHERE masa_id = $1", UUID(m1["masa_id"]))
    await business_client.put(f"/business-api/salon/masalar/{m1['masa_id']}/durum", headers=calisan,
                              json={"durum": "bos"})
    sure = await pool.fetchval("SELECT sure_dk FROM doluluk_olaylari WHERE tur = 'masa_bos'")
    assert 49 <= sure <= 51
    r = await business_client.get("/business-api/salon", headers=sahip)
    assert r.json()["tahmin_kaynagi"] == "gecmis"

    # dün dolu unutulan masa bugün boş başlar
    await business_client.put(f"/business-api/salon/masalar/{m1['masa_id']}/durum", headers=sahip,
                              json={"durum": "dolu"})
    await pool.execute("UPDATE salon_masalar SET durum_degisti_at = now() - interval '2 days' WHERE business_id = $1", bid)
    r = await business_client.get("/business-api/salon", headers=sahip)
    assert all(m["durum"] == "bos" for m in r.json()["masalar"])


# ---------------------------------------------------------------------------
# sakinleşince haber ver
# ---------------------------------------------------------------------------
async def test_haber_ver(business_client, push_kutusu):
    from services.business.db import get_pool
    pool = get_pool()
    bid = await _isletme(pool)
    sahip = _bas(bid, "business")
    kullanici = uuid4()
    await business_client.put("/business-api/doluluk/kapasite", headers=sahip, json={"kapasite": 10})
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "giris", "adet": 9})

    r = await business_client.post(f"/business-api/businesses/{bid}/doluluk/haber-ver",
                                   headers=_bas(kullanici, "user"), json={"esik": 0.5})
    assert r.status_code == 204
    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk", headers=_bas(kullanici, "user"))
    assert r.json()["abone"] is True

    # kuyruk varken sakin sayılmaz
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "kuyruk_ekle"})
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "cikis", "adet": 6})
    assert push_kutusu == []
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "kuyruk_cikar"})
    assert len(push_kutusu) == 1 and push_kutusu[0]["recipient_id"] == str(kullanici)
    assert "Doluluk Lokantası" in push_kutusu[0]["title"]
    # tek seferlik: abonelik silindi
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "cikis"})
    assert len(push_kutusu) == 1


# ---------------------------------------------------------------------------
# keşif rozeti + sakin filtresi, popüler saat kaynağı, rapor
# ---------------------------------------------------------------------------
async def test_nearby_rozet_ve_sakin(business_client):
    from services.business.db import get_pool
    pool = get_pool()
    sakin = await _isletme(pool, "Sakin Yer", 41.0, 29.0)
    kalabalik = await _isletme(pool, "Kalabalık Yer", 41.001, 29.001)
    await _isletme(pool, "Bilinmeyen Yer", 41.002, 29.002)
    for bid, giris in [(sakin, 2), (kalabalik, 9)]:
        await business_client.put("/business-api/doluluk/kapasite", headers=_bas(bid, "business"), json={"kapasite": 10})
        await business_client.post("/business-api/doluluk/olay", headers=_bas(bid, "business"),
                                   json={"tur": "giris", "adet": giris})
    kul = _bas(uuid4(), "user")
    r = await business_client.get("/business-api/nearby", headers=kul, params={"lat": 41.0, "lng": 29.0})
    rozet = {x["business_name"]: x["doluluk"] for x in r.json()}
    assert rozet["Sakin Yer"]["oran"] == 0.2 and rozet["Kalabalık Yer"]["oran"] == 0.9
    assert rozet["Bilinmeyen Yer"] is None
    r = await business_client.get("/business-api/nearby", headers=kul,
                                  params={"lat": 41.0, "lng": 29.0, "sakin": "true"})
    assert [x["business_name"] for x in r.json()] == ["Sakin Yer"]


async def test_populer_saat_kaynagi_ve_rapor(business_client, sahte_auth):
    from services.business.db import get_pool
    pool = get_pool()
    bid = await _isletme(pool)
    sahip = _bas(bid, "business")
    kul = _bas(uuid4(), "user")
    await pool.execute(
        "INSERT INTO business_view_stats (business_id, dow, hour, views) VALUES ($1, 1, 12, 5)", bid)
    r = await business_client.get(f"/business-api/businesses/{bid}/popular-hours", headers=kul)
    assert r.json()[0]["kaynak"] == "ilgi"
    await pool.execute(
        "INSERT INTO doluluk_saatlik (business_id, dow, hour, toplam_oran, ornek, gun_sayisi) "
        "VALUES ($1, 5, 20, 5.6, 7, 7)", bid)
    r = await business_client.get(f"/business-api/businesses/{bid}/popular-hours", headers=kul)
    assert r.json() == [{"dow": 5, "hour": 20, "yogunluk": 80, "kaynak": "gercek"}]

    cid = await _calisan(business_client, bid, ["kayit"])
    await business_client.post("/business-api/doluluk/olay", headers=_bas(cid, "employee", bid),
                               json={"tur": "giris", "adet": 3})
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "siparis", "adet": 2})
    r = await business_client.get("/business-api/doluluk/rapor", headers=sahip)
    d = r.json()
    assert d["giris"] == 3 and d["siparis"] == 2
    adlar = {k["ad"]: k["kayit"] for k in d["kisi_bazinda"]}
    assert adlar == {"Ali": 1, "İşletme sahibi": 1}



# ---------------------------------------------------------------------------
# kat / bölüm / manzara
# ---------------------------------------------------------------------------
async def test_katlar_bolumler_manzara(business_client):
    from services.business.db import get_pool
    pool = get_pool()
    bid = await _isletme(pool, "Sahil Balık", 41.0, 29.0)
    sahip = _bas(bid, "business")
    post = business_client.post

    zemin = (await post("/business-api/salon/alanlar", headers=sahip,
                        json={"ad": "Zemin kat", "tur": "kat", "sira": 0})).json()
    ust = (await post("/business-api/salon/alanlar", headers=sahip,
                      json={"ad": "1. kat", "tur": "kat", "sira": 1, "ortam": "teras", "manzara": "deniz"})).json()
    assert ust["manzara"] == "deniz" and ust["ortam"] == "teras"
    r = await post("/business-api/salon/alanlar", headers=sahip, json={"ad": "1. kat"})
    assert r.status_code == 409                                                # aynı ad

    # aynı koordinat farklı katta serbest
    a1 = (await post("/business-api/salon/masalar", headers=sahip,
                     json={"alan_id": zemin["alan_id"], "ad": "Z1", "koltuk": 4, "x": 0, "y": 0})).json()
    d1 = (await post("/business-api/salon/masalar", headers=sahip,
                     json={"alan_id": ust["alan_id"], "ad": "D1", "koltuk": 2, "x": 0, "y": 0,
                           "oturma": "u_koltuk", "manzarali": True})).json()
    await post("/business-api/salon/masalar", headers=sahip,
               json={"alan_id": ust["alan_id"], "ad": "B1", "koltuk": 1, "x": 3, "y": 0, "sekil": "bar"})
    await business_client.put(f"/business-api/salon/masalar/{a1['masa_id']}/durum", headers=sahip,
                              json={"durum": "dolu"})

    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk")
    d = r.json()
    alan = {a["ad"]: a for a in d["alanlar"]}
    assert [a["ad"] for a in d["alanlar"]] == ["Zemin kat", "1. kat"]         # sıraya göre
    assert alan["Zemin kat"]["oran"] == 1.0 and alan["1. kat"]["oran"] == 0.0
    assert alan["1. kat"]["bos_masa"] == 2 and alan["1. kat"]["bos_koltuk"] == 3
    assert d["manzarali_bos_masa"] == 1

    # başka işletmenin alanına masa eklenemez; masayı kata taşıma
    baska = await _isletme(pool, "Başka")
    r = await post("/business-api/salon/masalar", headers=_bas(baska, "business"),
                   json={"alan_id": zemin["alan_id"], "ad": "X", "koltuk": 2, "x": 5, "y": 5})
    assert r.status_code == 404
    r = await business_client.patch(f"/business-api/salon/masalar/{d1['masa_id']}", headers=sahip,
                                    json={"alan_id": zemin["alan_id"], "x": 2, "y": 2})
    assert r.status_code == 200 and r.json()["alan_id"] == zemin["alan_id"]

    # masası olan alan silinmez
    r = await business_client.delete(f"/business-api/salon/alanlar/{zemin['alan_id']}", headers=sahip)
    assert r.status_code == 409

    # keşif: manzara rozeti ve filtresi (doluluk girmeyen ama manzarası olan da görünür)
    await _isletme(pool, "İç Lokanta", 41.001, 29.001)
    kul = _bas(uuid4(), "user")
    r = await business_client.get("/business-api/nearby", headers=kul,
                                  params={"lat": 41.0, "lng": 29.0, "manzara": "deniz"})
    assert [x["business_name"] for x in r.json()] == ["Sahil Balık"]
    assert r.json()[0]["doluluk"]["manzaralar"] == ["deniz"]

    # işletme silinince alanlar/masalar da gider (NO ACTION FK, aynı ifadede CASCADE)
    await pool.execute("DELETE FROM businesses WHERE business_id = $1", bid)
    assert await pool.fetchval("SELECT count(*) FROM salon_alanlari WHERE business_id = $1", bid) == 0



async def test_yerlesim_boyut_yon_oturma(business_client):
    """Çok hücreli ve dönük masalar: alan sınırı, çakışma, döndürme, alan küçültme."""
    from services.business.db import get_pool
    bid = await _isletme(get_pool())
    sahip = _bas(bid, "business")
    post, patch = business_client.post, business_client.patch
    alan = (await post("/business-api/salon/alanlar", headers=sahip,
                       json={"ad": "Bölüm 1", "tur": "bolum", "genislik": 6, "derinlik": 4})).json()
    assert (alan["genislik"], alan["derinlik"]) == (6, 4)
    A = alan["alan_id"]
    uzun = (await post("/business-api/salon/masalar", headers=sahip,
                       json={"alan_id": A, "ad": "U1", "koltuk": 6, "x": 0, "y": 0, "genislik": 3,
                             "derinlik": 1, "sekil": "dikdortgen", "oturma": "bank"})).json()
    assert uzun["oturma"] == "bank" and uzun["genislik"] == 3

    r = await post("/business-api/salon/masalar", headers=sahip,
                   json={"alan_id": A, "ad": "K1", "koltuk": 2, "x": 2, "y": 0})
    assert r.status_code == 409 and "U1" in r.json()["detail"]              # U1'in 3. hücresi
    r = await post("/business-api/salon/masalar", headers=sahip,
                   json={"alan_id": A, "ad": "K2", "koltuk": 2, "x": 5, "y": 3, "genislik": 2})
    assert r.status_code == 409 and "dışına" in r.json()["detail"]
    l = (await post("/business-api/salon/masalar", headers=sahip,
                    json={"alan_id": A, "ad": "L1", "koltuk": 5, "x": 4, "y": 1, "genislik": 2, "derinlik": 2,
                          "sekil": "kare", "oturma": "l_koltuk"})).json()

    # döndürme: 3×1 masa 90° dönünce 1×3 olur → x=0'da y 0-2'yi kaplar; alan derinliği 4, sığar
    r = await patch(f"/business-api/salon/masalar/{uzun['masa_id']}", headers=sahip, json={"yon": 90})
    assert r.status_code == 200 and r.json()["yon"] == 90
    # artık (2,0) boş
    r = await post("/business-api/salon/masalar", headers=sahip,
                   json={"alan_id": A, "ad": "K1", "koltuk": 2, "x": 2, "y": 0, "sekil": "yuvarlak",
                         "oturma": "berjer"})
    assert r.status_code == 201
    # L1'i K1'in üstüne taşımak çakışır
    r = await patch(f"/business-api/salon/masalar/{l['masa_id']}", headers=sahip, json={"x": 1, "y": 0})
    assert r.status_code == 409

    # alan küçültme: L1 (4..5, 1..2) 5 genişliğe sığmaz
    r = await patch(f"/business-api/salon/alanlar/{A}", headers=sahip, json={"genislik": 5})
    assert r.status_code == 409 and "L1" in r.json()["detail"]
    r = await patch(f"/business-api/salon/alanlar/{A}", headers=sahip, json={"genislik": 10})
    assert r.status_code == 200 and r.json()["genislik"] == 10

    r = await business_client.get(f"/business-api/businesses/{bid}/doluluk")
    masa = {m["ad"]: m for m in r.json()["masalar"]}
    assert masa["L1"]["oturma"] == "l_koltuk" and masa["K1"]["oturma"] == "berjer"
    assert r.json()["alanlar"][0]["genislik"] == 10



async def test_geri_al(business_client):
    from services.business.db import get_pool
    bid = await _isletme(get_pool())
    sahip = _bas(bid, "business")
    await business_client.put("/business-api/doluluk/kapasite", headers=sahip, json={"kapasite": 10})
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "giris", "adet": 4})
    await business_client.post("/business-api/doluluk/olay", headers=sahip, json={"tur": "cikis", "adet": 1})
    r = await business_client.post("/business-api/doluluk/geri-al", headers=sahip)
    assert r.status_code == 200 and r.json()["iceride"] == 4            # çıkış geri alındı
    r = await business_client.post("/business-api/doluluk/geri-al", headers=sahip)
    assert r.json()["iceride"] == 0                                     # giriş de
    r = await business_client.post("/business-api/doluluk/geri-al", headers=sahip)
    assert r.status_code == 404
