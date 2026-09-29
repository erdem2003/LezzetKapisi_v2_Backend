"""
2026-09-28 uçtan uca test turunun önemli bulgularının düzeltmeleri (hafiza/test_raporu_2026-09-28.md).

  - İstatistik: "son 24 saat" / 7-30-90 gün penceresi özet sayaçlara da uygulanır (window_*).
  - Menüm: sahibin listesi pasif ürünleri de getirir (/menu/mine).
  - Alerjen filtresi: "fındık / deniz ürünü" dışlar (exclude), içerenleri listelemez.
  - Moderasyon: kuyrukta işletme ADI döner.
"""

from uuid import uuid4

from tests.test_faz1_guven import isletme_olustur


def _yemek(ad, etiketler=()):
    return {"food_name": ad, "food_description": "t", "food_price": 50.0,
            "food_photo_url": "https://o/y.jpg", "category_ids": [1], "diet_tags": list(etiketler)}


async def test_istatistik_penceresi_tum_zamanlardan_ayri(business_client, auth_header):
    from services.business.db import get_pool
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    for yildiz in (5, 3):
        await business_client.post(f"/business-api/businesses/{bid}/star",
                                   json={"star_value": yildiz}, headers=auth_header(uuid4(), "user"))
    await business_client.post(f"/business-api/businesses/{bid}/comment",
                               json={"comment": "güzel"}, headers=auth_header(uuid4(), "user"))
    # Bir oy ve yorum 10 gün önceye: tüm zamanlarda var, son 1 günde yok.
    pool = get_pool()
    await pool.execute("UPDATE business_stars SET created_at = now() - interval '10 days' "
                       "WHERE business_id = $1 AND star_value = 3", bid)
    await pool.execute("UPDATE business_comments SET created_at = now() - interval '10 days' "
                       "WHERE business_id = $1", bid)

    sahip = auth_header(bid, "business")
    gun = (await business_client.get(f"/business-api/businesses/{bid}/statistics?days=1",
                                     headers=sahip)).json()
    assert gun["window_star_count"] == 1 and gun["window_average_star"] == 5.0
    assert gun["window_comment_count"] == 0
    # (count_star gibi tüm zamanlar sayaçları Rating Worker'ın işi — testte worker yok.)

    ay = (await business_client.get(f"/business-api/businesses/{bid}/statistics?days=30",
                                    headers=sahip)).json()
    assert ay["window_star_count"] == 2 and ay["window_comment_count"] == 1
    assert ay["window_average_star"] == 4.0
    assert 0.0 <= ay["conversion_pct"] <= 100.0


async def test_menum_pasif_urunleri_de_getirir(menu_client, auth_header):
    bid = uuid4()
    sahip = auth_header(bid, "business")
    a = (await menu_client.post("/menu-api/menu", json=_yemek("Aktif"), headers=sahip)).json()
    p = (await menu_client.post("/menu-api/menu", json=_yemek("Pasif"), headers=sahip)).json()
    r = await menu_client.patch(f"/menu-api/menu/{p['menu_id']}", json={"active": False}, headers=sahip)
    assert r.status_code == 200, r.text

    herkes = await menu_client.get(f"/menu-api/menu?business_id={bid}", headers=auth_header(uuid4(), "user"))
    assert [m["food_name"] for m in herkes.json()] == ["Aktif"]      # herkese açık: yalnız aktif

    mine = await menu_client.get("/menu-api/menu/mine", headers=sahip)
    assert mine.status_code == 200
    durum = {m["food_name"]: m["active"] for m in mine.json()}
    assert durum == {"Aktif": True, "Pasif": False}
    assert a["menu_id"] in {m["menu_id"] for m in mine.json()}


async def test_menum_yalniz_isletmeye_acik(menu_client, auth_header):
    r = await menu_client.get("/menu-api/menu/mine", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 403


async def test_alerjen_etiketi_dislar(menu_client, auth_header):
    bid = uuid4()
    for ad, et in (("Fındıklı Vegan Kek", ["vegan", "findik_iceriyor"]),
                   ("Sade Vegan Kek", ["vegan"]),
                   ("Balık", ["deniz_urunu"])):
        await menu_client.post("/menu-api/menu", json=_yemek(ad, et), headers=auth_header(bid, "business"))
    kul = auth_header(uuid4(), "user")

    r = await menu_client.get("/menu-api/menu/by-diet?tags=vegan&exclude=findik_iceriyor", headers=kul)
    assert r.status_code == 200, r.text
    adlar = {m["food_name"] for m in r.json()}
    assert "Sade Vegan Kek" in adlar and "Fındıklı Vegan Kek" not in adlar

    # Yalnız hariç tutma da geçerli: fındık içermeyenler (bu işletmenin balığı dahil).
    r = await menu_client.get("/menu-api/menu/by-diet?exclude=findik_iceriyor", headers=kul)
    adlar = {m["food_name"] for m in r.json()}
    assert "Balık" in adlar and "Fındıklı Vegan Kek" not in adlar

    assert (await menu_client.get("/menu-api/menu/by-diet", headers=kul)).status_code == 422
    assert (await menu_client.get("/menu-api/menu/by-diet?exclude=uydurma", headers=kul)).status_code == 422


async def test_moderasyon_kuyrugu_isletme_adini_doner(business_client, auth_header):
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    yorum = (await business_client.post(f"/business-api/businesses/{bid}/comment",
                                        json={"comment": "reklam reklam"},
                                        headers=auth_header(uuid4(), "user"))).json()
    r = await business_client.post(f"/business-api/comments/{yorum['comment_id']}/report",
                                   json={"reason": "Reklam / spam"}, headers=auth_header(uuid4(), "user"))
    assert r.status_code == 204, r.text

    kuyruk = await business_client.get("/business-api/admin/reports", headers=auth_header(uuid4(), "admin"))
    assert kuyruk.status_code == 200
    bizim = [x for x in kuyruk.json() if x["comment_id"] == yorum["comment_id"]]
    assert bizim and bizim[0]["business_name"]


async def test_mesajlasma_durumu_ic_ucu(message_client, auth_header, internal_headers):
    """İşletme mesajlaşmayı açıp kapatınca business servisi bu ucu çağırır; açık sohbet
    ekranlarına canlı olay yayılır. İç uçtur: JWT ile çağrılamaz."""
    bid = uuid4()
    url = f"/message-api/internal/businesses/{bid}/messaging?enabled=false"
    assert (await message_client.post(url, headers=internal_headers)).status_code == 204
    assert (await message_client.post(url, headers=auth_header(bid, "business"))).status_code == 403
