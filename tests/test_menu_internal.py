"""
Mimari denetim bulgusu — chatbot artık menu_db'ye DOĞRUDAN (chatbot_ro ile) bağlanmıyor.

Bu dosya, chatbot'un eski repository'sinden TAŞINAN altı internal ucu sınar:
  GET  /menu-api/internal/foods
  GET  /menu-api/internal/categories
  GET  /menu-api/internal/categories/{id}/business-ids
  GET  /menu-api/internal/users/{id}/taste-profile
  GET  /menu-api/internal/users/{id}/tried-foods
  GET  /menu-api/internal/users/{id}/recommendations

İki şey doğrulanır: (a) internal token olmadan 401/403, (b) mutlu yolda doğru veri.
"""

from uuid import uuid4

KOFTE = 9      # food_categories.food_id — "kofte"
LAHMACUN = 13  # food_categories.food_id — "lahmacun"

INTERNAL_UCLAR = [
    ("GET", "/menu-api/internal/foods"),
    ("GET", "/menu-api/internal/categories"),
    ("GET", f"/menu-api/internal/categories/{KOFTE}/business-ids"),
    ("GET", f"/menu-api/internal/users/{uuid4()}/taste-profile"),
    ("GET", f"/menu-api/internal/users/{uuid4()}/tried-foods"),
    ("GET", f"/menu-api/internal/users/{uuid4()}/recommendations"),
]


async def urun_ekle(menu_client, auth_header, business_id, *, ad, fiyat, kategori):
    r = await menu_client.post(
        "/menu-api/menu",
        json={"food_name": ad, "food_description": "t", "food_price": fiyat,
              "food_photo_url": "https://o/f.jpg", "category_ids": [kategori]},
        headers=auth_header(business_id, "business"),
    )
    assert r.status_code == 201, r.text
    return r.json()["menu_id"]


async def yildiz_ver(menu_client, auth_header, menu_id, user_id, puan):
    r = await menu_client.post(
        f"/menu-api/menu/{menu_id}/star", json={"star_value": puan},
        headers=auth_header(user_id, "user"),
    )
    assert r.status_code == 200, r.text


async def yeniden_hesapla(menu_client, internal_headers, menu_id):
    r = await menu_client.post(
        f"/menu-api/internal/menu/{menu_id}/recompute-stats", headers=internal_headers,
    )
    assert r.status_code == 204, r.text


# ---------------------------------------------------------------------------
# internal token koruması — tokensiz her uç 401/403
# ---------------------------------------------------------------------------
async def test_tum_internal_uclar_tokensiz_reddedilir(menu_client):
    for yontem, yol in INTERNAL_UCLAR:
        resp = await menu_client.request(yontem, yol)
        assert resp.status_code in (401, 403), f"{yol} tokensiz erişime izin verdi"


async def test_tum_internal_uclar_yanlis_tokenle_reddedilir(menu_client):
    yanlis = {"X-Internal-Token": "yanlis-token"}
    for yontem, yol in INTERNAL_UCLAR:
        resp = await menu_client.request(yontem, yol, headers=yanlis)
        assert resp.status_code in (401, 403), f"{yol} yanlış token ile erişime izin verdi"


# ---------------------------------------------------------------------------
# GET /internal/foods
# ---------------------------------------------------------------------------
async def test_internal_foods_filtre_ve_siralama(menu_client, auth_header, internal_headers):
    b1, b2 = uuid4(), uuid4()
    ucuz = await urun_ekle(menu_client, auth_header, b1, ad="Mercimek Çorbası", fiyat=60.0, kategori=KOFTE)
    pahali = await urun_ekle(menu_client, auth_header, b1, ad="Köfte Tabağı", fiyat=120.0, kategori=KOFTE)
    baska_isletme = await urun_ekle(menu_client, auth_header, b2, ad="Lahmacun", fiyat=90.0, kategori=LAHMACUN)

    # sıralama: en ucuz önce
    r = await menu_client.get(
        "/menu-api/internal/foods", params={"sort": "cheapest", "limit": 10},
        headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    fiyatlar = [i["food_price"] for i in r.json()]
    assert fiyatlar == sorted(fiyatlar), "cheapest sıralaması artan olmalı"
    assert r.json()[0]["menu_id"] == ucuz

    # kategori filtresi: yalnızca kofte
    r = await menu_client.get(
        "/menu-api/internal/foods", params={"category_id": KOFTE}, headers=internal_headers,
    )
    ids = {i["menu_id"] for i in r.json()}
    assert ids == {ucuz, pahali}

    # işletme filtresi
    r = await menu_client.get(
        "/menu-api/internal/foods", params={"business_id": str(b2)}, headers=internal_headers,
    )
    ids = {i["menu_id"] for i in r.json()}
    assert ids == {baska_isletme}

    # metin araması
    r = await menu_client.get(
        "/menu-api/internal/foods", params={"text": "Lahmacun"}, headers=internal_headers,
    )
    assert {i["menu_id"] for i in r.json()} == {baska_isletme}

    # ids ile toplu okuma (karşılaştırma senaryosu)
    r = await menu_client.get(
        "/menu-api/internal/foods", params={"ids": f"{ucuz},{baska_isletme}"},
        headers=internal_headers,
    )
    assert {i["menu_id"] for i in r.json()} == {ucuz, baska_isletme}


async def test_internal_foods_pasif_urun_donmez(menu_client, auth_header, internal_headers):
    bid = uuid4()
    mid = await urun_ekle(menu_client, auth_header, bid, ad="Kaldırılan", fiyat=50.0, kategori=KOFTE)
    await menu_client.delete(f"/menu-api/menu/{mid}", headers=auth_header(bid, "business"))
    r = await menu_client.get("/menu-api/internal/foods", headers=internal_headers)
    assert mid not in {i["menu_id"] for i in r.json()}


# ---------------------------------------------------------------------------
# GET /internal/categories (+ business-ids)
# ---------------------------------------------------------------------------
async def test_internal_categories_isim_verilmezse_hepsi_doner(menu_client, internal_headers):
    r = await menu_client.get("/menu-api/internal/categories", headers=internal_headers)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 22


async def test_internal_categories_isimle_kismi_arama(menu_client, internal_headers):
    r = await menu_client.get(
        "/menu-api/internal/categories", params={"name": "pide"}, headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    adlar = [k["food_name"] for k in r.json()]
    assert "pide" in adlar


async def test_internal_business_ids_by_category(menu_client, auth_header, internal_headers):
    b1, b2 = uuid4(), uuid4()
    await urun_ekle(menu_client, auth_header, b1, ad="Lahmacun", fiyat=90.0, kategori=LAHMACUN)
    await urun_ekle(menu_client, auth_header, b2, ad="Köfte", fiyat=100.0, kategori=KOFTE)

    r = await menu_client.get(
        f"/menu-api/internal/categories/{LAHMACUN}/business-ids", headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json() == [str(b1)]


# ---------------------------------------------------------------------------
# #14 kişiselleştirme — taste-profile / tried-foods / recommendations
# ---------------------------------------------------------------------------
async def test_internal_taste_profile_ve_tried_foods(menu_client, auth_header, internal_headers):
    b1 = uuid4()
    user = uuid4()
    kofte = await urun_ekle(menu_client, auth_header, b1, ad="Köfte Ekmek", fiyat=120.0, kategori=KOFTE)
    corba = await urun_ekle(menu_client, auth_header, b1, ad="Mercimek Çorbası", fiyat=60.0, kategori=LAHMACUN)

    await yildiz_ver(menu_client, auth_header, kofte, user, 5)
    await yildiz_ver(menu_client, auth_header, corba, user, 3)

    r = await menu_client.get(
        f"/menu-api/internal/users/{user}/taste-profile", headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["toplam_oy"] == 2
    assert d["ortalama_verilen_puan"] == 4.0
    # yalnız 4+ verilen kategoriler ("kofte") beğenilen sayılır
    assert [k["kategori"] for k in d["begendigi_kategoriler"]] == ["kofte"]

    r = await menu_client.get(
        f"/menu-api/internal/users/{user}/tried-foods", headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    denenenler = r.json()
    assert [x["menu_id"] for x in denenenler] == [kofte, corba]   # en yüksek puan önce
    assert denenenler[0]["verdigi_puan"] == 5


async def test_internal_recommendations_denenmemisi_getirir(
    menu_client, auth_header, internal_headers,
):
    b1, b2 = uuid4(), uuid4()
    user, baskasi = uuid4(), uuid4()

    denenen = await urun_ekle(menu_client, auth_header, b1, ad="Köfte Ekmek", fiyat=120.0, kategori=KOFTE)
    onerilecek = await urun_ekle(menu_client, auth_header, b2, ad="Köfte Tabağı", fiyat=140.0, kategori=KOFTE)

    await yildiz_ver(menu_client, auth_header, denenen, user, 5)          # kofte'yi BEĞENDİ
    await yildiz_ver(menu_client, auth_header, onerilecek, baskasi, 4)    # başka öğe puanlı ama user DENEMEDİ
    await yeniden_hesapla(menu_client, internal_headers, onerilecek)

    r = await menu_client.get(
        f"/menu-api/internal/users/{user}/recommendations", headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    oneriler = {x["menu_id"] for x in r.json()}
    assert onerilecek in oneriler
    assert denenen not in oneriler, "zaten denenen öğe önerilmemeli"


async def test_internal_taste_profile_oy_vermeyen_kullanici_bos_doner(menu_client, internal_headers):
    r = await menu_client.get(
        f"/menu-api/internal/users/{uuid4()}/taste-profile", headers=internal_headers,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["toplam_oy"] == 0
    assert d["ortalama_verilen_puan"] is None
    assert d["begendigi_kategoriler"] == []


async def test_yemek_aramasi_turkce_harfsiz_yazimi_bulur(menu_client, auth_header, internal_headers):
    """Telefon testi: "kofteyi karsilastir" yazınca Chef "Köfte"yi bulamıyordu (ILIKE harf katlamaz)."""
    bid = uuid4()
    await urun_ekle(menu_client, auth_header, bid, ad="İzmir Köfte", fiyat=150, kategori=KOFTE)
    for sorgu in ("kofte", "KÖFTE", "izmir kofte"):
        r = await menu_client.get("/menu-api/internal/foods", params={"text": sorgu}, headers=internal_headers)
        assert [y["food_name"] for y in r.json()] == ["İzmir Köfte"], sorgu
