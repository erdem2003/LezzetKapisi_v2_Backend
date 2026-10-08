"""Ana sayfa "En iyiler" (top_rated) rafı Bayes ortalamasıyla sıralanır.

Düz ortalamada tek bir 5★ oy, çok oylu 4,5'lik işletmeyi geçiyordu (telefon testinde
"1 oyla 5,0" test işletmeleri rafın başındaydı)."""

from uuid import uuid4


async def _isletme(client, auth_header, ad, il):
    r = await client.post("/business-api/businesses", headers=auth_header(str(uuid4()), "business"),
                          json={"business_name": ad, "city": il, "latitude": 39.9, "longitude": 32.8,
                                "profile_photo": "https://ornek/foto.jpg"})
    assert r.status_code == 201, r.text
    return r.json()["business_id"]


async def _oyla(client, auth_header, bid, deger, kac):
    for _ in range(kac):
        r = await client.post(f"/business-api/businesses/{bid}/star", json={"star_value": deger},
                              headers=auth_header(str(uuid4()), role="user"))
        assert r.status_code in (200, 201), r.text


async def test_tek_oylu_5_yildiz_cok_oylu_isletmeyi_gecemez(business_client, auth_header, internal_headers):
    il = "81"   # testte başka işletme olmasın diye ayrı il
    tek = await _isletme(business_client, auth_header, "Tek Oylu", il)
    cok = await _isletme(business_client, auth_header, "Çok Oylu", il)
    await _oyla(business_client, auth_header, tek, 5.0, 1)
    await _oyla(business_client, auth_header, cok, 4.5, 8)
    for bid in (tek, cok):   # Rating Worker'ın yaptığı yeniden hesap (testte worker yok)
        r = await business_client.post(f"/business-api/internal/businesses/{bid}/recompute-stats", headers=internal_headers)
        assert r.status_code == 204, r.text

    r = await business_client.get("/business-api/businesses/curated",
                                  params={"kind": "top_rated", "city": il, "limit": 5},
                                  headers=auth_header(str(uuid4()), role="user"))
    assert r.status_code == 200, r.text
    sira = [b["business_id"] for b in r.json()]
    assert sira.index(cok) < sira.index(tek)
