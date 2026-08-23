"""
Faz 3 — #35 (kampanya) · #6 (koleksiyon) · #11 (diyet) · #19 (soru-cevap) ·
#21 (sahiplik) · #20 (popüler saatler) · #16 (sıralama şeffaflığı).

Sınanan bitti sayılma ölçütleri:
  #35 → süresi dolan kampanya akışta GÖRÜNMÜYOR (silinmiyor, sadece görünmüyor)
  #6  → özel koleksiyon başkasına 404; sıralama korunuyor; hesap silinince gidiyor
  #11 → çoklu etiket VE ile birleşiyor; geçersiz etiket 422 (sessiz boş liste DEĞİL)
  #19 → işletme cevabı rozetli ve önce; yalnız soran silebiliyor
  #21 → yanlış kod sayaç artırıyor, 5 denemede kilitleniyor; doğru kodda verified_at doluyor
  #20 → yoğunluk 0-100 normalize
  #16 → yanıt "neye göre sıralı" etiketini taşıyor
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(**ek) -> dict:
    g = {"business_name": "Keşif Test", "city": "06", "latitude": LAT,
         "longitude": LNG, "profile_photo": "https://o/f.jpg"}
    g.update(ek)
    return g


async def isletme_ac(client, auth_header, bid, **ek):
    return await client.post("/business-api/businesses", json=yeni_isletme(**ek),
                             headers=auth_header(bid, "business"))


def gelecek(saat: int = 6) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=saat)).isoformat()


# ---------------------------------------------------------------------------
# #35 — Kampanya
# ---------------------------------------------------------------------------
async def test_kampanya_yayinlanir_ve_akista_gorunur(business_client, auth_header):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        "/business-api/campaigns",
        json={"title": "Bugün %20 indirim", "body": "18:00'e kadar", "expires_at": gelecek()},
        headers=auth_header(bid, "business"),
    )
    assert r.status_code == 201, r.text

    akis = await business_client.get("/business-api/campaigns/feed",
                                     headers=auth_header(uuid4(), "user"))
    assert any(k["title"] == "Bugün %20 indirim" for k in akis.json())


async def test_gecmis_tarihli_kampanya_reddedilir(business_client, auth_header):
    """Süresiz/geçmiş kampanya, unutulmuş kampanyadır."""
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        "/business-api/campaigns",
        json={"title": "Geçmiş kampanya", "expires_at": gelecek(-2)},
        headers=auth_header(bid, "business"),
    )
    assert r.status_code == 422


async def test_suresi_dolan_kampanya_akista_gorunmez_ama_silinmez(business_client, auth_header):
    """Silmek geçmişi yok ederdi ve silme işini yapacak bir cronjob gerektirirdi."""
    from services.business import db

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        "/business-api/campaigns",
        json={"title": "Süresi dolacak", "expires_at": gelecek()},
        headers=auth_header(bid, "business"),
    )
    cid = r.json()["campaign_id"]

    await db.get_pool().execute(
        """UPDATE campaigns SET starts_at = now() - interval '2 days',
                                expires_at = now() - interval '1 day'
            WHERE campaign_id = $1""", cid,
    )

    akis = await business_client.get("/business-api/campaigns/feed",
                                     headers=auth_header(uuid4(), "user"))
    assert not any(k["campaign_id"] == cid for k in akis.json()), "süresi dolan akışta"

    kendi = await business_client.get("/business-api/campaigns/mine",
                                      headers=auth_header(bid, "business"))
    kayit = next(k for k in kendi.json() if k["campaign_id"] == cid)
    assert kayit["aktif"] is False


async def test_baskasinin_kampanyasi_silinemez(business_client, auth_header):
    bid, baska = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        "/business-api/campaigns", json={"title": "Benim duyurum", "expires_at": gelecek()},
        headers=auth_header(bid, "business"),
    )
    cid = r.json()["campaign_id"]
    sil = await business_client.delete(f"/business-api/campaigns/{cid}",
                                       headers=auth_header(baska, "business"))
    assert sil.status_code == 404


async def test_kampanya_ortalama_puan_ve_mesafe_alanlari_dogru_doner(
    business_client, auth_header, internal_headers,
):
    """Figma 'B — Bilgi yoğun' kart tasarımı puan + mesafe gösteriyor; ikisi de repository
    JOIN'inden gelmeli. mesafe_m yalnızca /yakinimda ucunda dolar, /feed'de None kalır."""
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid, business_name="Puanlı Kampanya Yeri")
    await business_client.post(f"/business-api/businesses/{bid}/star", json={"star_value": 4},
                               headers=auth_header(uuid4(), "user"))
    await business_client.post(
        f"/business-api/internal/businesses/{bid}/recompute-stats", headers=internal_headers,
    )
    await business_client.post(
        "/business-api/campaigns",
        json={"title": "Puanlı kampanya", "expires_at": gelecek()},
        headers=auth_header(bid, "business"),
    )

    akis = await business_client.get("/business-api/campaigns/feed",
                                     headers=auth_header(uuid4(), "user"))
    kayit = next(k for k in akis.json() if k["title"] == "Puanlı kampanya")
    assert kayit["average_star"] == 4
    assert kayit["mesafe_m"] is None, "feed'de mesafe_m None olmalı, yalnızca /yakinimda dolar"

    yakin = await business_client.get(
        f"/business-api/campaigns/yakinimda?lat={LAT}&lng={LNG}&radius_m=5000",
        headers=auth_header(uuid4(), "user"),
    )
    kayit2 = next(k for k in yakin.json() if k["title"] == "Puanlı kampanya")
    assert kayit2["average_star"] == 4
    assert kayit2["mesafe_m"] is not None and kayit2["mesafe_m"] < 100


async def test_kampanya_yakinimdaki_mesafeye_gore_siralanir(business_client, auth_header):
    """Yakınımda sekmesi: cekilis_repo.nearby() ile aynı desen, en yakın önce sıralanmalı."""
    yakin_id, uzak_id = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, yakin_id, business_name="Yakın İşletme",
                     latitude=LAT, longitude=LNG)
    await isletme_ac(business_client, auth_header, uzak_id, business_name="Uzak İşletme",
                     latitude=LAT + 0.05, longitude=LNG + 0.05)
    await business_client.post(
        "/business-api/campaigns", json={"title": "Yakın kampanya", "expires_at": gelecek()},
        headers=auth_header(yakin_id, "business"),
    )
    await business_client.post(
        "/business-api/campaigns", json={"title": "Uzak kampanya", "expires_at": gelecek()},
        headers=auth_header(uzak_id, "business"),
    )

    r = await business_client.get(
        f"/business-api/campaigns/yakinimda?lat={LAT}&lng={LNG}&radius_m=100000",
        headers=auth_header(uuid4(), "user"),
    )
    basliklar = [k["title"] for k in r.json()]
    assert basliklar.index("Yakın kampanya") < basliklar.index("Uzak kampanya")


async def test_kampanya_bugun_biten_filtresi_dogru_kayitlari_doner(business_client, auth_header):
    """bugun_biten=true → yalnızca expires_at bugün içinde kalan kampanyalar döner."""
    from services.business import db

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    bugun = await business_client.post(
        "/business-api/campaigns", json={"title": "Bugün bitecek", "expires_at": gelecek()},
        headers=auth_header(bid, "business"),
    )
    yarin = await business_client.post(
        "/business-api/campaigns", json={"title": "Yarın bitecek", "expires_at": gelecek(30)},
        headers=auth_header(bid, "business"),
    )
    bugun_id, yarin_id = bugun.json()["campaign_id"], yarin.json()["campaign_id"]

    await db.get_pool().execute(
        "UPDATE campaigns SET expires_at = CURRENT_DATE + interval '23 hours' "
        "WHERE campaign_id = $1", bugun_id,
    )
    await db.get_pool().execute(
        "UPDATE campaigns SET expires_at = now() + interval '2 days' WHERE campaign_id = $1",
        yarin_id,
    )

    akis = await business_client.get(
        "/business-api/campaigns/feed?bugun_biten=true",
        headers=auth_header(uuid4(), "user"),
    )
    basliklar = [k["title"] for k in akis.json()]
    assert "Bugün bitecek" in basliklar
    assert "Yarın bitecek" not in basliklar


# ---------------------------------------------------------------------------
# #6 — Koleksiyon
# ---------------------------------------------------------------------------
async def test_ozel_koleksiyon_baskasina_gorunmez(user_client, auth_header):
    """404 dönüyor, 403 DEĞİL: 403 koleksiyonun VARLIĞINI sızdırırdı."""
    a, b = uuid4(), uuid4()
    r = await user_client.post(
        "/user-api/collections", json={"title": "Gizli listem", "is_public": False},
        headers=auth_header(a, "user"),
    )
    kid = r.json()["collection_id"]

    kendi = await user_client.get(f"/user-api/collections/{kid}", headers=auth_header(a, "user"))
    assert kendi.status_code == 200

    baska = await user_client.get(f"/user-api/collections/{kid}", headers=auth_header(b, "user"))
    assert baska.status_code == 404


async def test_acik_koleksiyon_herkese_gorunur(user_client, auth_header):
    """Favoriden farkı ve varlık sebebi: başkasına gösterilebilir olması."""
    a, b = uuid4(), uuid4()
    r = await user_client.post(
        "/user-api/collections", json={"title": "Çankaya dönercileri", "is_public": True},
        headers=auth_header(a, "user"),
    )
    kid = r.json()["collection_id"]
    baska = await user_client.get(f"/user-api/collections/{kid}", headers=auth_header(b, "user"))
    assert baska.status_code == 200


async def test_koleksiyon_ogesi_idempotent(user_client, auth_header):
    a = uuid4()
    hedef = uuid4()
    r = await user_client.post("/user-api/collections", json={"title": "Liste"},
                               headers=auth_header(a, "user"))
    kid = r.json()["collection_id"]
    for _ in range(3):
        await user_client.post(
            f"/user-api/collections/{kid}/items",
            json={"target_type": "business", "target_id": str(hedef)},
            headers=auth_header(a, "user"),
        )
    detay = await user_client.get(f"/user-api/collections/{kid}", headers=auth_header(a, "user"))
    assert detay.json()["item_count"] == 1


async def test_koleksiyon_sirasi_korunur(user_client, auth_header):
    """Sıralama koleksiyonun anlamının parçası ("en iyiden en kötüye")."""
    a = uuid4()
    r = await user_client.post("/user-api/collections", json={"title": "Sıralı liste"},
                               headers=auth_header(a, "user"))
    kid = r.json()["collection_id"]
    hedefler = [uuid4() for _ in range(3)]
    for h in hedefler:
        await user_client.post(
            f"/user-api/collections/{kid}/items",
            json={"target_type": "business", "target_id": str(h)},
            headers=auth_header(a, "user"),
        )

    tersi = list(reversed(hedefler))
    await user_client.post(
        f"/user-api/collections/{kid}/reorder",
        json={"items": [{"target_type": "business", "target_id": str(h)} for h in tersi]},
        headers=auth_header(a, "user"),
    )
    detay = await user_client.get(f"/user-api/collections/{kid}", headers=auth_header(a, "user"))
    gelen = [o["target_id"] for o in detay.json()["items"]]
    assert gelen == [str(h) for h in tersi]


async def test_baskasinin_koleksiyonuna_oge_eklenemez(user_client, auth_header):
    a, b = uuid4(), uuid4()
    r = await user_client.post("/user-api/collections", json={"title": "A'nın listesi"},
                               headers=auth_header(a, "user"))
    kid = r.json()["collection_id"]
    ekle = await user_client.post(
        f"/user-api/collections/{kid}/items",
        json={"target_type": "business", "target_id": str(uuid4())},
        headers=auth_header(b, "user"),
    )
    assert ekle.status_code == 404


# ---------------------------------------------------------------------------
# #11 — Diyet / alerjen filtresi
# ---------------------------------------------------------------------------
async def test_diyet_etiketleri_kaydediliyor(menu_client, auth_header):
    bid = uuid4()
    r = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Mercimek Çorbası", "food_description": "t", "food_price": 60.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1],
              "diet_tags": ["vegan", "glutensiz"]},
        headers=auth_header(bid, "business"),
    )
    assert r.status_code == 201, r.text
    assert set(r.json()["diet_tags"]) == {"vegan", "glutensiz"}


async def test_gecersiz_etiket_reddedilir(menu_client, auth_header):
    """DB'de de CHECK var — istemciye güvenilmez."""
    bid = uuid4()
    r = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Uydurma", "food_description": "t", "food_price": 10.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1],
              "diet_tags": ["gluten-free"]},
        headers=auth_header(bid, "business"),
    )
    assert r.status_code == 422, "kapalı sözlük şemada zorlanmadı (DB CHECK'e kalmış)"


async def test_diyet_filtresi_ve_ile_birlesir(menu_client, auth_header):
    """VEYA olsaydı, alerjisi olan biri için YANLIŞ cevap dönerdi."""
    bid = uuid4()
    for ad, etiketler in (("Vegan Salata", ["vegan"]),
                          ("Vegan Glutensiz Kek", ["vegan", "glutensiz"])):
        await menu_client.post(
            "/menu-api/menu",
            json={"food_name": ad, "food_description": "t", "food_price": 50.0,
                  "food_photo_url": "https://o/y.jpg", "category_ids": [1],
                  "diet_tags": etiketler},
            headers=auth_header(bid, "business"),
        )
    r = await menu_client.get("/menu-api/menu/by-diet?tags=vegan,glutensiz",
                              headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200, r.text
    adlar = [m["food_name"] for m in r.json()]
    assert "Vegan Glutensiz Kek" in adlar
    assert "Vegan Salata" not in adlar, "VEYA gibi davrandı — ikisini birden sağlamalıydı"


async def test_gecersiz_filtre_etiketi_422(menu_client, auth_header):
    """Sessizce boş liste dönmek DAHA KÖTÜ: kullanıcı "glutensiz yemek yok" sanırdı."""
    r = await menu_client.get("/menu-api/menu/by-diet?tags=uydurma_etiket",
                              headers=auth_header(uuid4(), "user"))
    assert r.status_code == 422


async def test_duzenlemede_diyet_etiketi_kaybolmaz(menu_client, auth_header):
    """Unutulan alan yüzünden "glutensiz" işaretinin kaybolması TEHLİKELİ olurdu."""
    bid = uuid4()
    r = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Glutensiz Ekmek", "food_description": "t", "food_price": 40.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1],
              "diet_tags": ["glutensiz"]},
        headers=auth_header(bid, "business"),
    )
    mid = r.json()["menu_id"]
    g = await menu_client.patch(f"/menu-api/menu/{mid}", json={"food_price": 45.0},
                                headers=auth_header(bid, "business"))
    assert g.json()["diet_tags"] == ["glutensiz"], "etiket sessizce kayboldu"


# ---------------------------------------------------------------------------
# #19 — Soru-Cevap
# ---------------------------------------------------------------------------
async def test_isletme_cevabi_rozetli_ve_once(business_client, auth_header):
    """Herkes cevaplayabilir ama işletmenin cevabı rozetli ve listede önce."""
    bid, soran, baskasi = uuid4(), uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    s = await business_client.post(
        f"/business-api/businesses/{bid}/questions",
        json={"question": "Otoparkınız var mı?"}, headers=auth_header(soran, "user"),
    )
    qid = s.json()["question_id"]

    await business_client.post(f"/business-api/questions/{qid}/answers",
                               json={"answer": "Sanırım var."},
                               headers=auth_header(baskasi, "user"))
    await business_client.post(f"/business-api/questions/{qid}/answers",
                               json={"answer": "Evet, 20 araçlık."},
                               headers=auth_header(bid, "business"))

    liste = await business_client.get(f"/business-api/businesses/{bid}/questions",
                                      headers=auth_header(uuid4(), "user"))
    cevaplar = liste.json()[0]["answers"]
    assert cevaplar[0]["is_owner"] is True, "işletme cevabı önce gelmedi"
    assert cevaplar[1]["is_owner"] is False


async def test_yalniz_soran_silebilir(business_client, auth_header):
    bid, soran, baskasi = uuid4(), uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid)
    s = await business_client.post(
        f"/business-api/businesses/{bid}/questions",
        json={"question": "Rezervasyon alıyor musunuz?"}, headers=auth_header(soran, "user"),
    )
    qid = s.json()["question_id"]

    r = await business_client.delete(f"/business-api/questions/{qid}",
                                     headers=auth_header(baskasi, "user"))
    assert r.status_code == 404
    r = await business_client.delete(f"/business-api/questions/{qid}",
                                     headers=auth_header(soran, "user"))
    assert r.status_code == 204


# ---------------------------------------------------------------------------
# #21 — Doğrulanmış sahiplik
# ---------------------------------------------------------------------------
async def test_dogru_kod_isletmeyi_dogrular(business_client, auth_header):
    from services.business import db
    from services.business.repository import qa_repo as qa

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    kod = "123456"
    await qa.start_verification(db.get_pool(), bid, kod)

    r = await business_client.post("/business-api/businesses/verify/confirm",
                                   json={"code": kod}, headers=auth_header(bid, "business"))
    assert r.status_code == 200, r.text
    dogrulandi = await db.get_pool().fetchval(
        "SELECT verified_at FROM businesses WHERE business_id = $1", bid,
    )
    assert dogrulandi is not None


async def test_yanlis_kod_sayac_artirir_ve_kilitler(business_client, auth_header):
    """6 haneli kod brute-force ile 10^6 denemede bulunur; 5 deneme sınırı bunu
    pratikte imkânsız kılıyor."""
    from services.business import db
    from services.business.repository import qa_repo as qa

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    await qa.start_verification(db.get_pool(), bid, "111111")

    for _ in range(qa.MAX_DENEME):
        r = await business_client.post("/business-api/businesses/verify/confirm",
                                       json={"code": "999999"},
                                       headers=auth_header(bid, "business"))
        assert r.status_code == 400

    r = await business_client.post("/business-api/businesses/verify/confirm",
                                   json={"code": "111111"}, headers=auth_header(bid, "business"))
    assert r.status_code == 429


async def test_suresi_dolmus_kod_reddedilir(business_client, auth_header):
    from services.business import db
    from services.business.repository import qa_repo as qa

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    await qa.start_verification(db.get_pool(), bid, "222222")
    await db.get_pool().execute(
        "UPDATE business_verifications SET expires_at = now() - interval '1 minute' "
        "WHERE business_id = $1", bid,
    )
    r = await business_client.post("/business-api/businesses/verify/confirm",
                                   json={"code": "222222"}, headers=auth_header(bid, "business"))
    assert r.status_code == 410


def test_kod_tahmin_edilebilir_degil():
    """`random` yerine `secrets`: tahmin edilebilir kod doğrulamayı anlamsız kılardı."""
    from services.business.repository import qa_repo as qa

    kodlar = {qa.uret_kod() for _ in range(200)}
    assert len(kodlar) > 150, "kod üreteci yeterince rastgele değil"
    assert all(len(k) == 6 and k.isdigit() for k in kodlar)


# ---------------------------------------------------------------------------
# #20 — Popüler saatler
# ---------------------------------------------------------------------------
async def test_populer_saatler_normalize_edilir(business_client, auth_header):
    """Ham sayı ("47 görüntüleme") bir şey söylemez; soru "NE ZAMAN yoğun"."""
    from services.business import db
    from services.business.repository import qa_repo as qa

    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    await db.get_pool().execute(
        """INSERT INTO business_view_stats (business_id, dow, hour, views)
           VALUES ($1, 1, 12, 10), ($1, 1, 20, 40), ($1, 2, 12, 20)""", bid,
    )
    sonuc = await qa.popular_hours(db.get_pool(), bid)
    yogunluklar = {(r["dow"], r["hour"]): r["yogunluk"] for r in sonuc}
    assert yogunluklar[(1, 20)] == 100, "en yoğun saat 100 olmalı"
    assert yogunluklar[(1, 12)] == 25
    assert all(0 <= r["yogunluk"] <= 100 for r in sonuc)


async def test_verisiz_isletmede_populer_saat_bos(business_client, auth_header):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.get(f"/business-api/businesses/{bid}/popular-hours",
                                  headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# #16 — Sıralama şeffaflığı
# ---------------------------------------------------------------------------
async def test_yanit_neye_gore_sirali_soyluyor(business_client, auth_header):
    """Rakiplerin hiçbirinde yok: kullanıcı listeyi neye göre gördüğünü bilmiyor."""
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid, business_name="Şeffaflık Testi")
    r = await business_client.get("/business-api/businesses/discover?q=Şeffaflık&sort=rating",
                                  headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200, r.text
    f = r.json()["filters"]
    assert f["sort"] == "rating"
    assert "en az" in f["sort_label"], "eşik kullanıcıya söylenmiyor"


def test_siralama_etiketi_backendden_geliyor():
    """Metin backend'de: sıralama kuralı burada tanımlı, açıklaması da burada olmalı.
    Ayrı yerlerde dursaydı biri değişip diğeri kalır, arayüz YANLIŞ kural anlatırdı."""
    from services.business.repository import businesses_repo as br

    assert br.sort_aciklama("verified") != br.sort_aciklama("rating")
    assert br.sort_aciklama("bilinmeyen_siralama") == br.sort_aciklama("name")


async def test_min_rating_filtresi_calisir(business_client, auth_header, internal_headers):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid, business_name="Puanlı Yer")
    await business_client.post(f"/business-api/businesses/{bid}/star", json={"star_value": 2},
                               headers=auth_header(uuid4(), "user"))
    await business_client.post(
        f"/business-api/internal/businesses/{bid}/recompute-stats", headers=internal_headers,
    )
    r = await business_client.get(
        "/business-api/businesses/discover?q=Puanlı&min_rating=4",
        headers=auth_header(uuid4(), "user"),
    )
    assert r.json()["filters"]["total"] == 0, "2 puanlı işletme min_rating=4 filtresini geçti"


# ---------------------------------------------------------------------------
# #37 — Kişiselleştirilmiş öneri (içerik tabanlı)
# ---------------------------------------------------------------------------
async def test_begenilen_kategoriden_oneri_gelir(menu_client, auth_header, internal_headers):
    """Kullanıcı Kebap'a 5 verdi → başka Kebap'lar önerilmeli."""
    bid, uid, baskasi = uuid4(), uuid4(), uuid4()

    async def urun(ad, kategori):
        r = await menu_client.post(
            "/menu-api/menu",
            json={"food_name": ad, "food_description": "t", "food_price": 100.0,
                  "food_photo_url": "https://o/y.jpg", "category_ids": [kategori]},
            headers=auth_header(bid, "business"),
        )
        return r.json()["menu_id"]

    begendigi = await urun("Adana Kebap", 1)
    onerilecek = await urun("Urfa Kebap", 1)
    alakasiz = await urun("Sütlaç", 5)

    # Kullanıcı kebaba 5 verdi
    await menu_client.post(f"/menu-api/menu/{begendigi}/star", json={"star_value": 5},
                           headers=auth_header(uid, "user"))
    # Diğer yemekler de puan almalı (count_star > 0 şartı)
    for mid in (onerilecek, alakasiz):
        await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": 5},
                               headers=auth_header(baskasi, "user"))
        await menu_client.post(f"/menu-api/internal/menu/{mid}/recompute-stats",
                               headers=internal_headers)

    r = await menu_client.get("/menu-api/menu/for-you", headers=auth_header(uid, "user"))
    assert r.status_code == 200, r.text
    adlar = [m["food_name"] for m in r.json()]
    assert "Urfa Kebap" in adlar, "beğendiği kategoriden öneri gelmedi"
    assert "Adana Kebap" not in adlar, "zaten denediği yemek önerildi"


async def test_dusuk_puanli_kategoriden_oneri_gelmez(menu_client, auth_header, internal_headers):
    """"Sevmediğin şeyden daha fazla" en kötü öneri türüdür — eşik (>=4) bunu keser."""
    bid, uid, baskasi = uuid4(), uuid4(), uuid4()

    async def urun(ad, kategori):
        r = await menu_client.post(
            "/menu-api/menu",
            json={"food_name": ad, "food_description": "t", "food_price": 100.0,
                  "food_photo_url": "https://o/y.jpg", "category_ids": [kategori]},
            headers=auth_header(bid, "business"),
        )
        return r.json()["menu_id"]

    sevmedigi = await urun("Sevmediğim Çorba", 7)
    ayni_kategori = await urun("Başka Çorba", 7)

    await menu_client.post(f"/menu-api/menu/{sevmedigi}/star", json={"star_value": 1},
                           headers=auth_header(uid, "user"))
    await menu_client.post(f"/menu-api/menu/{ayni_kategori}/star", json={"star_value": 5},
                           headers=auth_header(baskasi, "user"))
    await menu_client.post(f"/menu-api/internal/menu/{ayni_kategori}/recompute-stats",
                           headers=internal_headers)

    r = await menu_client.get("/menu-api/menu/for-you", headers=auth_header(uid, "user"))
    adlar = [m["food_name"] for m in r.json()]
    assert "Başka Çorba" not in adlar, "1 puan verdiği kategoriden öneri geldi"


async def test_yeni_kullaniciya_bos_liste(menu_client, auth_header):
    """SOĞUK BAŞLANGIÇ: hiç oy vermemiş kullanıcıya öneri ÜRETİLEMEZ.

    Rastgele yemek göstermek "kişiselleştirilmiş" demek olmazdı ve kullanıcıyı
    yanıltırdı; mobil bu durumda curated rafına düşer."""
    r = await menu_client.get("/menu-api/menu/for-you", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200
    assert r.json() == []


# ---------------------------------------------------------------------------
# #25 — Menüyü kameraya tut (OCR eşleştirme)
# ---------------------------------------------------------------------------
async def test_ocr_satirlari_menuyle_eslesiyor(menu_client, auth_header):
    """OCR "Adana Dürüm (Acılı)" okur, menüde "Adana Dürüm" yazar — eşleşmeli."""
    bid = uuid4()
    for ad in ("Adana Dürüm", "Mercimek Çorbası"):
        await menu_client.post(
            "/menu-api/menu",
            json={"food_name": ad, "food_description": "t", "food_price": 100.0,
                  "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
            headers=auth_header(bid, "business"),
        )

    r = await menu_client.post(
        "/menu-api/menu/match",
        json={"business_id": str(bid),
              "lines": ["Adana Dürüm (Acılı)", "MERCIMEK ÇORBASI", "Ayran 25 TL"]},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.status_code == 200, r.text
    eslesenler = {e["menu"]["food_name"] for e in r.json()}
    assert "Adana Dürüm" in eslesenler, "parantezli açıklama eşleşmeyi bozdu"
    assert "Mercimek Çorbası" in eslesenler, "büyük harf eşleşmeyi bozdu"


async def test_eslesmeyen_satir_donmez(menu_client, auth_header):
    """Bulanık eşleştirme YOK: yanlış eşleşme kullanıcıya BAŞKA bir yemeğin puanını
    gösterir — sessiz ve yanıltıcı bir hata. Eşleşmeyeni atlamak daha dürüst."""
    bid = uuid4()
    await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Lahmacun", "food_description": "t", "food_price": 80.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    r = await menu_client.post(
        "/menu-api/menu/match",
        json={"business_id": str(bid), "lines": ["Tavuk Şiş", "Künefe"]},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.json() == []


async def test_tam_eslesme_daha_yuksek_skor_alir(menu_client, auth_header):
    """Skor istemciye gidiyor: mobil düşük skorlu eşleşmeyi soluk gösterebilsin.
    "Emin değiliz" demek, yanlış eşleşmeyi kesin gibi sunmaktan iyidir."""
    bid = uuid4()
    await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Pide", "food_description": "t", "food_price": 90.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    tam = await menu_client.post(
        "/menu-api/menu/match", json={"business_id": str(bid), "lines": ["Pide"]},
        headers=auth_header(uuid4(), "user"),
    )
    kismi = await menu_client.post(
        "/menu-api/menu/match", json={"business_id": str(bid), "lines": ["Kıymalı Pide Porsiyon"]},
        headers=auth_header(uuid4(), "user"),
    )
    assert tam.json()[0]["skor"] == 100
    assert kismi.json()[0]["skor"] < 100


async def test_kisa_ocr_curufu_elenir(menu_client, auth_header):
    """1-2 harflik OCR çöpü ("TL", "x") her şeyle eşleşirdi."""
    bid = uuid4()
    await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "Su", "food_description": "t", "food_price": 10.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    r = await menu_client.post(
        "/menu-api/menu/match", json={"business_id": str(bid), "lines": ["TL", "x", "₺"]},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.json() == []


async def test_eslesen_yemek_puanlariyla_birlikte_doner(menu_client, auth_header,
                                                        internal_headers):
    """#25'in değeri bu: Yelp'in Menu Vision'ında yemek bazlı PUAN yok, bizde var."""
    bid, uid = uuid4(), uuid4()
    u = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": "İskender", "food_description": "t", "food_price": 250.0,
              "food_photo_url": "https://o/y.jpg", "category_ids": [1]},
        headers=auth_header(bid, "business"),
    )
    mid = u.json()["menu_id"]
    await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": 5},
                           headers=auth_header(uid, "user"))
    await menu_client.post(f"/menu-api/internal/menu/{mid}/recompute-stats",
                           headers=internal_headers)

    r = await menu_client.post(
        "/menu-api/menu/match", json={"business_id": str(bid), "lines": ["İskender"]},
        headers=auth_header(uuid4(), "user"),
    )
    menu = r.json()[0]["menu"]
    assert menu["average_star"] == 5.0
    assert menu["display_star_source"] in ("verified", "unverified")
