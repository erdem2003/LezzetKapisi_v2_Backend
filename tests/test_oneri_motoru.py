"""
Chef v2 öneri motoru (hafiza/chef-v2.md §18) — "Senin için" skoru, gerekçesi ve geri bildirimi.

Sınanan bitti sayılma ölçütleri:
  * her öneri skor + gerekçe taşıyor (Chef "Neden bunlar?" bunları cümleye çevirir)
  * aynı kategoriden en fazla 1 öneri (çeşitlilik)
  * "Bana göre değil" denen yemek gelmiyor; son karar geçerli (idempotent upsert)
  * geri bildirim kişiye özel — başka kullanıcının önerisini etkilemiyor
  * yetki: tokensiz 401; menüde olmayan yemek 404; "Daha çok böyle"ye neden verilmez (422)
  * KVKK: hesap silinince geri bildirim satırları da gidiyor
"""

from uuid import uuid4

import pytest

GB = "/menu-api/menu/for-you/feedback"
FOR_YOU = "/menu-api/menu/for-you"


@pytest.fixture
async def oneri_ortami(menu_client, auth_header, internal_headers):
    """Kullanıcı köfteye (kategori 9) 5 verdi; aday: 2 köfte + 1 pide (başkası puanladı)."""
    bid, uid, baskasi = uuid4(), uuid4(), uuid4()

    async def urun(ad, kategoriler, fiyat=100.0):
        r = await menu_client.post(
            "/menu-api/menu",
            json={"food_name": ad, "food_description": "t", "food_price": fiyat,
                  "food_photo_url": "https://o/y.jpg", "category_ids": kategoriler},
            headers=auth_header(bid, "business"),
        )
        assert r.status_code == 201, r.text
        return r.json()["menu_id"]

    begendigi = await urun("İnegöl Köfte", [9])
    pide_begendigi = await urun("Kıymalı Pide", [17])
    kofte1 = await urun("Izgara Köfte", [9])
    kofte2 = await urun("Kasap Köfte", [9])
    pide = await urun("Kaşarlı Pide", [17])

    for mid in (begendigi, pide_begendigi):
        await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": 5},
                               headers=auth_header(uid, "user"))
    for mid, yildiz in ((kofte1, 5), (kofte2, 4), (pide, 5)):
        await menu_client.post(f"/menu-api/menu/{mid}/star", json={"star_value": yildiz},
                               headers=auth_header(baskasi, "user"))
        await menu_client.post(f"/menu-api/internal/menu/{mid}/recompute-stats",
                               headers=internal_headers)
    return {"uid": uid, "baskasi": baskasi, "kofte1": kofte1, "kofte2": kofte2, "pide": pide}


async def _oneriler(menu_client, auth_header, uid) -> list[dict]:
    r = await menu_client.get(FOR_YOU, headers=auth_header(uid, "user"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_oneri_skor_ve_gerekce_tasir(menu_client, auth_header, oneri_ortami):
    """Gerekçe skor bileşenlerinden üretiliyor — LLM uydurmasın diye backend'de."""
    liste = await _oneriler(menu_client, auth_header, oneri_ortami["uid"])
    assert liste, "öneri gelmedi"
    for o in liste:
        assert 0 < o["skor"] <= 1.1
        assert o["gerekce"], "gerekçe boş"
        assert any(g.startswith("Sevdiğin kategoriden:") for g in o["gerekce"])
        assert "Bu yemeği henüz denemedin" in o["gerekce"]
    assert [o["skor"] for o in liste] == sorted((o["skor"] for o in liste), reverse=True)


async def test_ayni_kategoriden_tek_oneri(menu_client, auth_header, oneri_ortami):
    """Çeşitlilik: iki köfte adayı var, listede yalnız biri (daha yüksek puanlısı) olmalı."""
    adlar = [o["food_name"] for o in await _oneriler(menu_client, auth_header, oneri_ortami["uid"])]
    assert sum(ad.endswith("Köfte") for ad in adlar) == 1, adlar
    assert "Izgara Köfte" in adlar and "Kaşarlı Pide" in adlar


async def test_bana_gore_degil_denen_gelmez_son_karar_gecerli(menu_client, auth_header, oneri_ortami):
    o, uid = oneri_ortami, oneri_ortami["uid"]
    r = await menu_client.post(GB, json={"menu_id": o["kofte1"], "tur": "begenme", "neden": "gittim"},
                               headers=auth_header(uid, "user"))
    assert r.status_code == 204, r.text
    adlar = [x["food_name"] for x in await _oneriler(menu_client, auth_header, uid)]
    assert "Izgara Köfte" not in adlar, "'bana göre değil' denen yemek yine geldi"
    assert "Kasap Köfte" in adlar, "kategori boşaldı; sıradaki köfte gelmeliydi"

    # Fikir değişti: aynı yemeğe "daha çok böyle" — tek satır, son karar geçerli.
    r = await menu_client.post(GB, json={"menu_id": o["kofte1"], "tur": "begen"},
                               headers=auth_header(uid, "user"))
    assert r.status_code == 204
    adlar = [x["food_name"] for x in await _oneriler(menu_client, auth_header, uid)]
    assert "Izgara Köfte" in adlar


async def test_geri_bildirim_idempotent(menu_client, auth_header, oneri_ortami):
    from services.menu import db

    uid, mid = oneri_ortami["uid"], oneri_ortami["pide"]
    for _ in range(2):
        r = await menu_client.post(GB, json={"menu_id": mid, "tur": "begenme", "neden": "pahali"},
                                   headers=auth_header(uid, "user"))
        assert r.status_code == 204
    n = await db.get_pool().fetchval(
        "SELECT count(*) FROM oneri_geri_bildirim WHERE user_id = $1", uid)
    assert n == 1


async def test_geri_bildirim_kisiye_ozel(menu_client, auth_header, oneri_ortami):
    """A'nın "bana göre değil"i B'nin önerisini değiştirmemeli."""
    o = oneri_ortami
    b = uuid4()
    await menu_client.post(f"/menu-api/menu/{o['kofte2']}/star", json={"star_value": 5},
                           headers=auth_header(b, "user"))   # B de köfte seviyor
    once = [x["menu_id"] for x in await _oneriler(menu_client, auth_header, b)]
    await menu_client.post(GB, json={"menu_id": o["kofte1"], "tur": "begenme", "neden": "mutfak"},
                           headers=auth_header(o["uid"], "user"))
    sonra = [x["menu_id"] for x in await _oneriler(menu_client, auth_header, b)]
    assert once == sonra


async def test_geri_bildirim_tokensiz_401(menu_client, oneri_ortami):
    r = await menu_client.post(GB, json={"menu_id": oneri_ortami["pide"], "tur": "begen"})
    assert r.status_code == 401


async def test_begen_icin_neden_verilmez(menu_client, auth_header, oneri_ortami):
    r = await menu_client.post(GB, json={"menu_id": oneri_ortami["pide"], "tur": "begen", "neden": "uzak"},
                               headers=auth_header(oneri_ortami["uid"], "user"))
    assert r.status_code == 422


async def test_olmayan_yemege_geri_bildirim_404(menu_client, auth_header):
    r = await menu_client.post(GB, json={"menu_id": str(uuid4()), "tur": "begen"},
                               headers=auth_header(uuid4(), "user"))
    assert r.status_code == 404


async def test_ic_uc_gerekce_doner(menu_client, internal_headers, oneri_ortami):
    """Chef aynı skor ve gerekçeyi iç uçtan alır — tek doğruluk kaynağı."""
    r = await menu_client.get(f"/menu-api/internal/users/{oneri_ortami['uid']}/recommendations",
                              headers=internal_headers)
    assert r.status_code == 200, r.text
    assert r.json() and all(o["gerekce"] and o["skor"] is not None for o in r.json())


async def test_hesap_silinince_geri_bildirim_gider(menu_client, auth_header, internal_headers, oneri_ortami):
    from services.menu import db

    uid = oneri_ortami["uid"]
    await menu_client.post(GB, json={"menu_id": oneri_ortami["pide"], "tur": "begen"},
                           headers=auth_header(uid, "user"))
    r = await menu_client.delete(f"/menu-api/internal/menu/by-owner/{uid}", headers=internal_headers)
    assert r.status_code == 204
    n = await db.get_pool().fetchval(
        "SELECT count(*) FROM oneri_geri_bildirim WHERE user_id = $1", uid)
    assert n == 0, "KVKK: geri bildirim satırı kaldı"


def test_gerekce_metni():
    from services.menu.routers.menu import oneri_gerekcesi

    g = oneri_gerekcesi({"kategori_adi": "iskender", "kategori_uyumu": 0.8, "o_oy": 38, "o_yildiz": 4.62,
                         "o_fp_oy": 3, "o_fp": 8.4, "yorum_iyi": 12, "yorum_kotu": 0, "yeni_isletme": True})
    assert g == ["Sevdiğin kategoriden: İskender (uyum %80)", "Bu yemeği henüz denemedin",
                 "4,6 yıldız, 38 oy", "Fiyat/performans 8,4", "12 olumlu yorum",
                 "Bu işletmeyi henüz denemedin"]
