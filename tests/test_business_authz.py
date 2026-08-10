"""
Yetkilendirme — kimlik ≠ yetki.

İki katmanı da sınar:
  - rol kontrolü      (require_role) → yanlış rol 403
  - sahiplik kontrolü (sub == owner) → başkasının kaydına dokunma 403

Bu kural v1'den taşınan bir domain kuralıdır ("sender_id eşleşmezse 403") ve
D1'de deps.py'leri birleştirirken bozulmadığını buradan anlayacağız.
"""

from uuid import uuid4

BUSINESS_ID = uuid4()
BASKA_KULLANICI = uuid4()


def yeni_isletme(ad: str = "Test Ocakbaşı") -> dict:
    return {
        "business_name": ad,
        "city": "06",
        "district": "Çankaya",
        "latitude": 39.9208,
        "longitude": 32.8541,
        "profile_photo": "https://ornek/foto.jpg",
    }


async def isletme_olustur(client, auth_header, business_id=BUSINESS_ID):
    return await client.post(
        "/business-api/businesses",
        json=yeni_isletme(),
        headers=auth_header(business_id, "business"),
    )


# ---------------------------------------------------------------------------
# kimlik (401)
# ---------------------------------------------------------------------------
async def test_tokensiz_istek_401(business_client):
    resp = await business_client.get("/business-api/businesses/me")
    assert resp.status_code == 401


async def test_bozuk_token_401(business_client):
    resp = await business_client.get(
        "/business-api/businesses/me",
        headers={"Authorization": "Bearer uydurma.token.degeri"},
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# rol (403)
# ---------------------------------------------------------------------------
async def test_user_rolu_isletme_profili_olusturamaz(business_client, auth_header):
    resp = await business_client.post(
        "/business-api/businesses",
        json=yeni_isletme(),
        headers=auth_header(uuid4(), "user"),      # rol: user → yetkisiz
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# sahiplik (403)
# ---------------------------------------------------------------------------
async def test_isletme_kendine_puan_veremez(business_client, auth_header):
    """Şişirme/istismar engeli: sub == business_id ise yıldız reddedilir."""
    await isletme_olustur(business_client, auth_header)

    resp = await business_client.post(
        f"/business-api/businesses/{BUSINESS_ID}/star",
        json={"star_value": 5},
        headers=auth_header(BUSINESS_ID, "business"),
    )
    assert resp.status_code == 403


async def test_baskasinin_yorumu_silinemez(business_client, auth_header):
    await isletme_olustur(business_client, auth_header)
    yazar = uuid4()

    yorum = await business_client.post(
        f"/business-api/businesses/{BUSINESS_ID}/comment",
        json={"comment": "Gayet lezzetliydi."},
        headers=auth_header(yazar, "user"),
    )
    yorum_id = yorum.json()["comment_id"]

    # Yorumu BAŞKASI silmeye çalışıyor
    resp = await business_client.delete(
        f"/business-api/businesses/{BUSINESS_ID}/comments/{yorum_id}",
        headers=auth_header(BASKA_KULLANICI, "user"),
    )
    assert resp.status_code == 403


async def test_kendi_yorumunu_silebilir(business_client, auth_header):
    """Karşı durum: sahibi silebilmeli (403 kuralı fazla geniş olmasın)."""
    await isletme_olustur(business_client, auth_header)
    yazar = uuid4()

    yorum = await business_client.post(
        f"/business-api/businesses/{BUSINESS_ID}/comment",
        json={"comment": "Silinecek yorum."},
        headers=auth_header(yazar, "user"),
    )
    yorum_id = yorum.json()["comment_id"]

    resp = await business_client.delete(
        f"/business-api/businesses/{BUSINESS_ID}/comments/{yorum_id}",
        headers=auth_header(yazar, "user"),
    )
    assert resp.status_code == 200
