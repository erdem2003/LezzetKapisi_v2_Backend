"""
Mimari denetim — chatbot'un business_db'ye DOĞRUDAN bağlanan chatbot_ro rolünü
kapatan 3 yeni internal uç: /internal/businesses (liste), /internal/businesses/nearby
(PostGIS), /internal/comments/{id} (yorum özeti ham girdisi).

Token koruması test_internal_token.py'de sınanıyor; burada yalnızca MUTLU YOL —
doğru veri, doğru şekilde dönüyor mu.
"""
from uuid import uuid4

LAT, LNG = 39.9208, 32.8541


def yeni_isletme(**ek) -> dict:
    g = {"business_name": "Chatbot Internal Test", "city": "06", "latitude": LAT,
         "longitude": LNG, "profile_photo": "https://o/f.jpg"}
    g.update(ek)
    return g


async def isletme_ac(client, auth_header, bid, **ek):
    return await client.post("/business-api/businesses", json=yeni_isletme(**ek),
                             headers=auth_header(bid, "business"))


# ---------------------------------------------------------------------------
# /internal/businesses — city/ids/names/text filtreleri
# ---------------------------------------------------------------------------
async def test_internal_businesses_city_ile_bulur(business_client, auth_header, internal_headers):
    bid = uuid4()
    r = await isletme_ac(business_client, auth_header, bid)
    assert r.status_code == 201, r.text

    resp = await business_client.get(
        "/business-api/internal/businesses?city=06", headers=internal_headers
    )
    assert resp.status_code == 200
    gelen = [b["business_id"] for b in resp.json()]
    assert str(bid) in gelen


async def test_internal_businesses_ids_ile_toplu_okur(business_client, auth_header, internal_headers):
    """ids parametresi TEK sorguda birden çok işletmeyi getirmeli (N+1'e düşmesin)."""
    bid1, bid2 = uuid4(), uuid4()
    await isletme_ac(business_client, auth_header, bid1, business_name="Birinci Lokanta")
    await isletme_ac(business_client, auth_header, bid2, business_name="İkinci Lokanta")

    resp = await business_client.get(
        f"/business-api/internal/businesses?ids={bid1},{bid2}", headers=internal_headers
    )
    assert resp.status_code == 200
    gelen = {b["business_id"] for b in resp.json()}
    assert gelen == {str(bid1), str(bid2)}


async def test_internal_businesses_names_ile_tam_eslesme_arar(business_client, auth_header, internal_headers):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid, business_name="Adana Ocakbaşı")

    resp = await business_client.get(
        "/business-api/internal/businesses?names=Adana%20Ocakbaşı", headers=internal_headers
    )
    assert resp.status_code == 200
    assert any(b["business_id"] == str(bid) for b in resp.json())


async def test_internal_businesses_gecersiz_id_422(business_client, internal_headers):
    resp = await business_client.get(
        "/business-api/internal/businesses?ids=gecersiz-uuid", headers=internal_headers
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# /internal/businesses/nearby — PostGIS, TAM kayıt (id değil profil + sayaç)
# ---------------------------------------------------------------------------
async def test_internal_businesses_nearby_tam_kayit_doner(business_client, auth_header, internal_headers):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)

    resp = await business_client.get(
        f"/business-api/internal/businesses/nearby?lat={LAT}&lng={LNG}&radius_m=1000",
        headers=internal_headers,
    )
    assert resp.status_code == 200
    kayit = next((b for b in resp.json() if b["business_id"] == str(bid)), None)
    assert kayit is not None
    assert "mesafe_m" in kayit
    assert "average_star" in kayit          # oynak sayaç TAZE bindirilmiş


# ---------------------------------------------------------------------------
# /internal/comments/{business_id} — yorum özeti ham girdisi
# ---------------------------------------------------------------------------
async def test_internal_comments_yorum_metinlerini_doner(business_client, auth_header, internal_headers):
    bid = uuid4()
    await isletme_ac(business_client, auth_header, bid)
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Yemekler çok lezzetliydi."},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.status_code == 201, r.text

    resp = await business_client.get(
        f"/business-api/internal/comments/{bid}", headers=internal_headers
    )
    assert resp.status_code == 200
    assert "Yemekler çok lezzetliydi." in resp.json()["comments"]


async def test_internal_comments_olmayan_isletme_bos_liste(business_client, internal_headers):
    resp = await business_client.get(
        f"/business-api/internal/comments/{uuid4()}", headers=internal_headers
    )
    assert resp.status_code == 200
    assert resp.json() == {"comments": []}
