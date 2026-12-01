"""
Faz 1 — güven katmanı ve zengin profil: #1 · #2 · #3 · #4 · #12 · #23.

Bu dosyanın sınadığı şey "uç 200 dönüyor mu" değil, faz dosyalarındaki
**bitti sayılma ölçütleri**:

  #1  → open_now filtresi kapalı işletmeyi eler
  #2  → kendi yorumuna oy 403; sort=helpful gerçekten sıralıyor
  #3  → bildirilen yorum moderasyondan sonra listeden düşüyor
  #4  → aynı hesap kısa sürede çok yorum yazamıyor (429)
  #12 → başka işletmenin istatistiği 403; cevap yorumla birlikte dönüyor
  #23 → 150 m içinden yazılan yorum rozetli, uzaktan yazılan rozetsiz,
        konum göndermeyen istemci hata almıyor
"""

from uuid import UUID, uuid4

import pytest

from shared import cache

# Ankara Kızılay civarı — nearby/#23 hesapları için sabit bir referans nokta.
LAT, LNG = 39.9208, 32.8541


def yeni_isletme(ad: str = "Test Ocakbaşı", **ek) -> dict:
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


# ---------------------------------------------------------------------------
# #1 — Zengin profil: saat / telefon / fiyat segmenti
# ---------------------------------------------------------------------------
async def test_zengin_profil_alanlari_kaydediliyor(business_client, auth_header):
    bid = uuid4()
    resp = await isletme_olustur(
        business_client, auth_header, bid,
        phone="+90 312 000 00 00",
        website="https://ornek.com",
        price_level=2,
        opening_hours={"1": [["09:00", "22:00"]], "7": []},
        amenities=["wifi", "otopark"],
    )
    assert resp.status_code == 201, resp.text
    veri = resp.json()
    assert veri["phone"] == "+90 312 000 00 00"
    assert veri["price_level"] == 2
    assert veri["opening_hours"] == {"1": [["09:00", "22:00"]], "7": []}
    assert veri["amenities"] == ["wifi", "otopark"]
    # open_now HESAPLANIR (veritabanında tutulmaz) → saat girildiyse bool döner.
    assert veri["open_now"] in (True, False)


async def test_saat_girilmemisse_open_now_null(business_client, auth_header):
    """None ile False FARKLIDIR: 'bilmiyoruz' ile 'kapalı' aynı şey değil."""
    bid = uuid4()
    resp = await isletme_olustur(business_client, auth_header, bid)
    assert resp.json()["open_now"] is None


async def test_bozuk_calisma_saati_422(business_client, auth_header):
    resp = await isletme_olustur(
        business_client, auth_header, uuid4(),
        opening_hours={"9": [["09:00", "22:00"]]},      # 9. gün yok
    )
    assert resp.status_code == 422


async def test_open_now_filtresi_kapali_isletmeyi_eler(business_client, auth_header):
    """#1 bitti ölçütü: ?open_now=true kapalı işletmeleri eliyor."""
    acik, kapali = uuid4(), uuid4()
    # Her gün 00:00–23:59 açık / her gün kapalı (boş liste).
    hep_acik = {str(g): [["00:00", "23:59"]] for g in range(1, 8)}
    hep_kapali = {str(g): [] for g in range(1, 8)}
    await isletme_olustur(business_client, auth_header, acik, ad="Hep Açık", opening_hours=hep_acik)
    await isletme_olustur(business_client, auth_header, kapali, ad="Hep Kapalı", opening_hours=hep_kapali)

    resp = await business_client.get(
        "/business-api/nearby",
        params={"lat": LAT, "lng": LNG, "radius_m": 5000, "open_now": "true"},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200
    idler = [i["business_id"] for i in resp.json()]
    assert str(acik) in idler
    assert str(kapali) not in idler


async def test_price_level_filtresi(business_client, auth_header):
    ucuz, pahali = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, ucuz, ad="Ucuz", price_level=1)
    await isletme_olustur(business_client, auth_header, pahali, ad="Pahalı", price_level=4)

    resp = await business_client.get(
        "/business-api/nearby",
        params={"lat": LAT, "lng": LNG, "price_level": 1},
        headers=auth_header(uuid4(), "user"),
    )
    idler = [i["business_id"] for i in resp.json()]
    assert str(ucuz) in idler and str(pahali) not in idler


# ---------------------------------------------------------------------------
# #23 — Konumla doğrulanmış yorum
# ---------------------------------------------------------------------------
async def test_yerinde_yazilan_yorum_rozetli(business_client, auth_header):
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Buradan yazıyorum.", "latitude": LAT, "longitude": LNG},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 201
    assert resp.json()["verified_at_location"] is True


async def test_uzaktan_yazilan_yorum_rozetsiz(business_client, auth_header):
    """~1 km uzaktan (0.01 derece enlem ≈ 1.1 km) yazılan yorum rozet ALMAZ."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Evden yazıyorum.", "latitude": LAT + 0.01, "longitude": LNG},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 201
    assert resp.json()["verified_at_location"] is False


async def test_konumsuz_yorum_hata_vermez(business_client, auth_header):
    """Konum izni vermeyen kullanıcı yorum yazabilmeli — rozet almaz, o kadar."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Konum yok."},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 201
    assert resp.json()["verified_at_location"] is False


async def test_sort_trusted_dogrulanmislari_one_alir(business_client, auth_header):
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    # Önce rozetsiz, SONRA rozetli yaz: varsayılan sıralama (en yeni) rozetliyi
    # zaten öne alırdı; testin anlamlı olması için tersini kuruyoruz.
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "uzaktan", "latitude": LAT + 0.01, "longitude": LNG},
        headers=auth_header(uuid4(), "user"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "yerinde", "latitude": LAT, "longitude": LNG},
        headers=auth_header(uuid4(), "user"),
    )
    resp = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        params={"sort": "trusted"},
        headers=auth_header(uuid4(), "user"),
    )
    yorumlar = resp.json()
    assert yorumlar[0]["comment"] == "yerinde"
    assert yorumlar[0]["verified_at_location"] is True


# ---------------------------------------------------------------------------
# #2 — Yararlılık oyu
# ---------------------------------------------------------------------------
async def test_kendi_yorumuna_oy_veremez(business_client, auth_header):
    bid, yazar = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    yorum = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Kendi yorumum."},
        headers=auth_header(yazar, "user"),
    )
    cid = yorum.json()["comment_id"]
    resp = await business_client.put(
        f"/business-api/comments/{cid}/vote",
        json={"vote": 1},
        headers=auth_header(yazar, "user"),
    )
    assert resp.status_code == 403


async def test_oy_tek_kez_sayilir_ve_degistirilebilir(business_client, auth_header):
    bid, yazar, oylayan = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    yorum = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Faydalı bir yorum."},
        headers=auth_header(yazar, "user"),
    )
    cid = yorum.json()["comment_id"]

    # Aynı kullanıcı iki kez +1 → sayaç 1 kalmalı (upsert).
    for _ in range(2):
        r = await business_client.put(
            f"/business-api/comments/{cid}/vote",
            json={"vote": 1}, headers=auth_header(oylayan, "user"),
        )
        assert r.status_code == 204

    liste = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        headers=auth_header(oylayan, "user"),
    )
    kayit = liste.json()[0]
    assert kayit["helpful_up"] == 1 and kayit["helpful_score"] == 1
    assert kayit["my_vote"] == 1          # mobil oku dolu göstersin diye

    # Fikir değiştir: -1 → yine tek satır, skor -1.
    await business_client.put(
        f"/business-api/comments/{cid}/vote",
        json={"vote": -1}, headers=auth_header(oylayan, "user"),
    )
    liste = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        headers=auth_header(oylayan, "user"),
    )
    kayit = liste.json()[0]
    assert kayit["helpful_up"] == 0 and kayit["helpful_down"] == 1 and kayit["helpful_score"] == -1

    # Oyu geri çek (vote=0) → sayaç sıfırlanır.
    await business_client.put(
        f"/business-api/comments/{cid}/vote",
        json={"vote": 0}, headers=auth_header(oylayan, "user"),
    )
    liste = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        headers=auth_header(oylayan, "user"),
    )
    assert liste.json()[0]["helpful_score"] == 0
    assert liste.json()[0]["my_vote"] is None


async def test_sort_helpful_calisiyor(business_client, auth_header):
    """#2 bitti ölçütü: sort=helpful faydalı bulunanı öne alıyor."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "eski ama faydalı"}, headers=auth_header(uuid4(), "user"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "yeni ama oysuz"}, headers=auth_header(uuid4(), "user"),
    )
    await business_client.put(
        f"/business-api/comments/{ilk.json()['comment_id']}/vote",
        json={"vote": 1}, headers=auth_header(uuid4(), "user"),
    )

    yeni_once = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        headers=auth_header(uuid4(), "user"),
    )
    assert yeni_once.json()[0]["comment"] == "yeni ama oysuz"     # varsayılan: en yeni

    faydali_once = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        params={"sort": "helpful"}, headers=auth_header(uuid4(), "user"),
    )
    assert faydali_once.json()[0]["comment"] == "eski ama faydalı"


# ---------------------------------------------------------------------------
# #3 — Bildirme ve moderasyon
# ---------------------------------------------------------------------------
async def test_bildirim_idempotent_ve_moderasyon_yorumu_gizler(
    business_client, auth_header, internal_headers
):
    bid, yazar, bildiren = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    yorum = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "uygunsuz içerik"}, headers=auth_header(yazar, "user"),
    )
    cid = yorum.json()["comment_id"]

    # Aynı kullanıcı iki kez bildirir → ikisi de 204, ama kuyrukta TEK kayıt olur.
    for _ in range(2):
        r = await business_client.post(
            f"/business-api/comments/{cid}/report",
            json={"reason": "hakaret"}, headers=auth_header(bildiren, "user"),
        )
        assert r.status_code == 204

    kuyruk = await business_client.get("/business-api/internal/reports", headers=internal_headers)
    assert kuyruk.status_code == 200
    kayitlar = [k for k in kuyruk.json() if k["comment_id"] == cid]
    assert len(kayitlar) == 1

    # Moderasyon kararı: kaldır → yorum listeden düşer, count_comments azalır.
    onceki = await business_client.get(
        f"/business-api/businesses/{bid}", headers=auth_header(uuid4(), "user")
    )
    karar = await business_client.post(
        f"/business-api/internal/reports/{kayitlar[0]['report_id']}/resolve",
        json={"status": "removed"}, headers=internal_headers,
    )
    assert karar.status_code == 204

    liste = await business_client.get(
        f"/business-api/businesses/{bid}/comments", headers=auth_header(uuid4(), "user")
    )
    assert liste.json() == []
    sonraki = await business_client.get(
        f"/business-api/businesses/{bid}", headers=auth_header(uuid4(), "user")
    )
    assert sonraki.json()["count_comments"] == onceki.json()["count_comments"] - 1


async def test_moderasyon_ucu_disaridan_kapali(business_client, auth_header):
    """Internal uç JWT ile çağrılamaz — token yanlış katmandan gelemez (C1)."""
    resp = await business_client.get(
        "/business-api/internal/reports", headers=auth_header(uuid4(), "user")
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# #12 — İşletme paneli
# ---------------------------------------------------------------------------
async def test_baska_isletmenin_istatistigi_403(business_client, auth_header):
    bid, baskasi = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.get(
        f"/business-api/businesses/{bid}/statistics",
        headers=auth_header(baskasi, "business"),
    )
    assert resp.status_code == 403


async def test_istatistik_ozet_ve_histogram(business_client, auth_header):
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    for yildiz in (5, 5, 3):
        await business_client.post(
            f"/business-api/businesses/{bid}/star",
            json={"star_value": yildiz}, headers=auth_header(uuid4(), "user"),
        )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "güzel"}, headers=auth_header(uuid4(), "user"),
    )

    resp = await business_client.get(
        f"/business-api/businesses/{bid}/statistics",
        headers=auth_header(bid, "business"),
    )
    assert resp.status_code == 200
    veri = resp.json()
    kovalar = {k["yildiz"]: k["adet"] for k in veri["star_histogram"]}
    assert kovalar[5] == 2 and kovalar[3] == 1
    assert veri["count_comments"] == 1
    assert veri["unanswered_comments"] == 1        # cevaplanmamış yorum sayacı
    assert isinstance(veri["label_trend"], list)   # #27 — eğri (henüz boş olabilir)


async def test_yoruma_cevap_yalniz_sahibi(business_client, auth_header):
    bid, baskasi = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    yorum = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "servis yavaştı"}, headers=auth_header(uuid4(), "user"),
    )
    cid = yorum.json()["comment_id"]

    yabanci = await business_client.post(
        f"/business-api/comments/{cid}/reply",
        json={"reply": "ben cevaplıyorum"}, headers=auth_header(baskasi, "business"),
    )
    assert yabanci.status_code == 403

    sahibi = await business_client.post(
        f"/business-api/comments/{cid}/reply",
        json={"reply": "Uyarınız için teşekkürler."}, headers=auth_header(bid, "business"),
    )
    assert sahibi.status_code == 200

    # Cevap yorumla BİRLİKTE döner (ayrı istek gerekmez).
    liste = await business_client.get(
        f"/business-api/businesses/{bid}/comments", headers=auth_header(uuid4(), "user")
    )
    assert liste.json()[0]["reply"] == "Uyarınız için teşekkürler."
    assert liste.json()[0]["replied_at"] is not None


# ---------------------------------------------------------------------------
# #5 — Toplu okuma ucu (favori listesinin N+1 çözümü)
# ---------------------------------------------------------------------------
async def test_batch_ucu_tek_sorguda_doner(business_client, auth_header):
    b1, b2 = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, b1, ad="Bir")
    await isletme_olustur(business_client, auth_header, b2, ad="İki")
    yok = uuid4()

    resp = await business_client.get(
        "/business-api/businesses/batch",
        params={"ids": f"{b1},{b2},{yok}"},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200
    idler = {i["business_id"] for i in resp.json()}
    assert idler == {str(b1), str(b2)}     # silinmiş hedef sessizce dönmez


async def test_batch_50_siniri(business_client, auth_header):
    resp = await business_client.get(
        "/business-api/businesses/batch",
        params={"ids": ",".join(str(uuid4()) for _ in range(51))},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# #4 — Kullanıcı bazlı hız sınırı
# ---------------------------------------------------------------------------
@pytest.fixture
async def cache_acik():
    """Hız sınırı sayacı Cache Redis'te tutuluyor; testlerde app lifespan çalışmadığı
    için bağlantıyı elle açıyoruz. Redis yoksa test ATLANIR — sınır fail-open olduğu
    için 'Redis yok' bir başarısızlık değil, ölçülemeyen bir durumdur."""
    import redis.asyncio as redis

    url = "redis://localhost:6379/1"
    client = await cache.init_cache(url)
    try:
        await client.ping()
    except Exception:
        await cache.close_cache()
        pytest.skip("Cache Redis erişilemiyor; hız sınırı ölçülemiyor.")
    await client.flushdb()          # yalnızca test veritabanı (DB 1)
    yield client
    await client.flushdb()
    await cache.close_cache()


async def test_hesap_bazli_hiz_siniri_429(business_client, auth_header, cache_acik):
    """#4 bitti ölçütü: aynı hesap kısa sürede çok yorum yazmaya çalışınca 429 alıyor.

    Sınır hesap (token sub) bazlıdır: aynı IP'den FARKLI hesaplar etkilenmez."""
    bid, yazar = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    kodlar = []
    for i in range(7):              # limit 5 / 5 dk
        r = await business_client.post(
            f"/business-api/businesses/{bid}/comment",
            json={"comment": f"yorum {i}"}, headers=auth_header(yazar, "user"),
        )
        kodlar.append(r.status_code)

    assert kodlar[:5] == [201] * 5
    assert kodlar[5] == 429 and kodlar[6] == 429

    # Başka hesap aynı anda etkilenmemeli (IP değil HESAP bazlı olduğunun kanıtı).
    baskasi = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "ben yeni geldim"}, headers=auth_header(uuid4(), "user"),
    )
    assert baskasi.status_code == 201


# ---------------------------------------------------------------------------
# Ana sayfa "Herkesin konuştuğu yerler" balonu (2026-12-01) — olumlu=true süzgeci
# ---------------------------------------------------------------------------
async def test_olumlu_suzgeci_yalniz_tamamen_olumlu_yorumu_dondurur(business_client, auth_header):
    """Balonda şikâyetli ya da henüz sınıflanmamış yorum çıkmamalı; etiketler dışarı verilmez."""
    from services.business import db
    from services.business.repository import businesses_repo as br

    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    idler = {}
    for metin in ("levrek ızgara tam kıvamında", "manzara güzel ama garson kaba", "henüz sınıflanmadı"):
        r = await business_client.post(
            f"/business-api/businesses/{bid}/comment",
            json={"comment": metin}, headers=auth_header(uuid4(), "user"),
        )
        assert r.status_code == 201, r.text
        idler[metin] = r.json()["comment_id"]
    await br.classify_comment(db.get_pool(), UUID(idler["levrek ızgara tam kıvamında"]), [6])
    await br.classify_comment(db.get_pool(), UUID(idler["manzara güzel ama garson kaba"]), [6, 2])

    tumu = await business_client.get(
        f"/business-api/businesses/{bid}/comments", headers=auth_header(uuid4(), "user"),
    )
    assert len(tumu.json()) == 3                                   # varsayılan davranış değişmedi

    olumlu = await business_client.get(
        f"/business-api/businesses/{bid}/comments",
        params={"olumlu": "true", "sort": "helpful", "limit": 3},
        headers=auth_header(uuid4(), "user"),
    )
    assert olumlu.status_code == 200, olumlu.text
    assert [y["comment"] for y in olumlu.json()] == ["levrek ızgara tam kıvamında"]
    assert "labels" not in olumlu.json()[0]
