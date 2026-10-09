"""
#31 Gastro-pasaport (damga defteri, kullanıcı seçimi 2026-10-09).

  * 22 kategorinin hepsi döner; puan/yorum verilen kategori "denendi" damgası alır
  * vizeler: puan verilen işletmelerin ilçeleri, ilin toplam ilçesi, sıradaki öneri
  * kimliksiz istek 401
"""

from uuid import uuid4


async def test_pasaport_damgalari(menu_client, auth_header, internal_headers):
    bid, uid = uuid4(), uuid4()
    r = await menu_client.post("/menu-api/menu", headers=auth_header(bid, "business"),
                               json={"food_name": "Urfa Köfte", "food_description": "t", "food_price": 100.0,
                                     "food_photo_url": "https://o/y.jpg", "category_ids": [9]})
    mid = r.json()["menu_id"]
    bos = (await menu_client.get("/menu-api/menu/me/pasaport", headers=auth_header(uid))).json()
    assert bos["toplam"] == 22 and bos["denenen"] == 0

    await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": 4}, headers=auth_header(uid))
    p = (await menu_client.get("/menu-api/menu/me/pasaport", headers=auth_header(uid))).json()
    kofte = next(d for d in p["damgalar"] if d["food_id"] == 9)
    assert p["denenen"] == 1 and kofte["denendi"] and kofte["ad"] == "Köfte" and kofte["ilk"]
    assert (await menu_client.get("/menu-api/menu/me/pasaport")).status_code == 401


async def test_ilce_vizeleri(business_client, auth_header):
    uid = uuid4()
    isletmeler = []
    for ad, ilce in (("V1", "Konak"), ("V2", "Bornova"), ("V3", "Bornova"), ("V4", "Buca")):
        bid = uuid4()
        await business_client.post("/business-api/businesses", headers=auth_header(bid, "business"),
                                   json={"business_name": ad, "city": "35", "district": ilce,
                                         "latitude": 38.42, "longitude": 27.14, "profile_photo": "https://o/f.jpg"})
        isletmeler.append(bid)
    bos = (await business_client.get("/business-api/businesses/me/vizeler", headers=auth_header(uid))).json()
    assert bos == {"plaka": None, "toplam_ilce": 0, "ilceler": [], "siradaki": None}

    for bid in isletmeler[:2]:                       # Konak + Bornova
        await business_client.post(f"/business-api/businesses/{bid}/star", json={"star_value": 5},
                                   headers=auth_header(uid))
    v = (await business_client.get("/business-api/businesses/me/vizeler", headers=auth_header(uid))).json()
    assert v["plaka"] == "35" and v["ilceler"] == ["Bornova", "Konak"]
    assert v["toplam_ilce"] >= 2 and v["siradaki"] == "Buca"
    assert (await business_client.get("/business-api/businesses/me/vizeler")).status_code == 401
