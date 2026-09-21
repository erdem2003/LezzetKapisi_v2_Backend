"""
Internal uç koruması (C1) — X-Internal-Token.

Bu dosya C1'i KİLİTLER: internal uçlar worker'ların çağırdığı, JWT taşımayan
uçlardır. Koruma yanlışlıkla kaldırılırsa (ör. yeni bir uç eklenip dependency
unutulursa) burası kırmızıya döner.

Gateway (nginx) bu yolları zaten dışarıya kapatıyor; burada sınanan İKİNCİ
katman — gateway'i baypas eden çağrılar için.
"""

from uuid import uuid4

YANLIS = {"X-Internal-Token": "yanlis-token"}


# ---------------------------------------------------------------------------
# business-ids
# ---------------------------------------------------------------------------
async def test_tokensiz_internal_403(business_client):
    resp = await business_client.get("/business-api/internal/business-ids?city=06")
    assert resp.status_code == 403


async def test_yanlis_token_403(business_client):
    resp = await business_client.get(
        "/business-api/internal/business-ids?city=06", headers=YANLIS
    )
    assert resp.status_code == 403


async def test_dogru_token_gecer(business_client, internal_headers):
    resp = await business_client.get(
        "/business-api/internal/business-ids?city=06", headers=internal_headers
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# recompute-stats
# ---------------------------------------------------------------------------
async def test_recompute_tokensiz_403(business_client):
    resp = await business_client.post(
        f"/business-api/internal/businesses/{uuid4()}/recompute-stats"
    )
    assert resp.status_code == 403


async def test_recompute_dogru_token_gecer(business_client, internal_headers):
    resp = await business_client.post(
        f"/business-api/internal/businesses/{uuid4()}/recompute-stats",
        headers=internal_headers,
    )
    assert resp.status_code == 204          # olmayan işletme için de sessizce no-op


# ---------------------------------------------------------------------------
# internal/businesses (chatbot — mimari denetim)
# ---------------------------------------------------------------------------
async def test_internal_businesses_tokensiz_403(business_client):
    resp = await business_client.get("/business-api/internal/businesses?city=06")
    assert resp.status_code == 403


async def test_internal_businesses_dogru_token_gecer(business_client, internal_headers):
    resp = await business_client.get(
        "/business-api/internal/businesses?city=06", headers=internal_headers
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# internal/businesses/nearby (chatbot — mimari denetim)
# ---------------------------------------------------------------------------
async def test_internal_businesses_nearby_tokensiz_403(business_client):
    resp = await business_client.get(
        "/business-api/internal/businesses/nearby?lat=39.92&lng=32.85"
    )
    assert resp.status_code == 403


async def test_internal_businesses_nearby_dogru_token_gecer(business_client, internal_headers):
    resp = await business_client.get(
        "/business-api/internal/businesses/nearby?lat=39.92&lng=32.85",
        headers=internal_headers,
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# internal/comments/{business_id} (chatbot — mimari denetim)
# ---------------------------------------------------------------------------
async def test_internal_comments_tokensiz_403(business_client):
    resp = await business_client.get(f"/business-api/internal/comments/{uuid4()}")
    assert resp.status_code == 403


async def test_internal_comments_dogru_token_gecer(business_client, internal_headers):
    resp = await business_client.get(
        f"/business-api/internal/comments/{uuid4()}", headers=internal_headers
    )
    assert resp.status_code == 200
    assert resp.json() == {"comments": []}


# ---------------------------------------------------------------------------
# JWT internal ucu AÇMAZ — iki mekanizma birbirinin yerine geçmez
# ---------------------------------------------------------------------------
async def test_jwt_internal_uca_yetmez(business_client, auth_header):
    """Geçerli bir kullanıcı token'ı internal uca erişim vermez."""
    resp = await business_client.get(
        "/business-api/internal/business-ids?city=06",
        headers=auth_header(uuid4(), "business"),
    )
    assert resp.status_code == 403
