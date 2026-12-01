"""
Test raporu 2026-11-24 #0 — hesap silinince ortalamalar yeniden hesaplanmalı.

Hata: KVKK silme akışı kullanıcının oy satırlarını siliyordu ama business_stats /
menu_stats ÖNBELLEKTİR; yeniden hesaplanmadığı için silinen kişinin oyu, o kayda biri
yeni oy verene kadar ortalamada "hayalet" olarak kalıyordu.
"""

from uuid import uuid4

from tests.test_cekilis_dogrulama import isletme_olustur  # noqa: F401


async def test_hesap_silinince_isletme_ortalamasi_duzelir(business_client, auth_header):
    from services.business import db
    from services.business.repository import businesses_repo as br

    pool = db.get_pool()
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    kalan, silinecek = uuid4(), uuid4()
    await pool.execute(
        "INSERT INTO business_stars (sender_id, business_id, star_value) VALUES ($1,$2,5),($3,$2,1)",
        kalan, bid, silinecek,
    )
    await pool.execute(
        "INSERT INTO business_stars (sender_id, business_id, star_value, verification_level) "
        "VALUES ($1,$2,3,2)", uuid4(), bid,
    )
    await br.recompute_stats(pool, bid)
    once = await pool.fetchrow(
        "SELECT count_star, average_star FROM business_stats WHERE business_id=$1", bid)
    assert once["count_star"] == 3 and abs(once["average_star"] - 3.0) < 1e-9

    await br.delete_business_data(pool, silinecek, uuid4())     # KVKK hesap silme

    sonra = await pool.fetchrow(
        "SELECT count_star, total_star, average_star, count_star_verified, average_star_verified "
        "FROM business_stats WHERE business_id=$1", bid)
    assert sonra["count_star"] == 2
    assert sonra["total_star"] == 8
    assert abs(sonra["average_star"] - 4.0) < 1e-9
    assert sonra["count_star_verified"] == 1
    assert abs(sonra["average_star_verified"] - 3.0) < 1e-9


async def test_hesap_silinince_menu_ortalamasi_duzelir(menu_client):
    from services.menu import db
    from services.menu.repository import menu_repo

    pool = db.get_pool()
    mid, sahip = uuid4(), uuid4()
    await pool.execute(
        "INSERT INTO menu_items (menu_id, business_id, food_name, food_price) VALUES ($1,$2,'Test',100)",
        mid, sahip,
    )
    await pool.execute("INSERT INTO menu_stats (menu_id) VALUES ($1) ON CONFLICT DO NOTHING", mid)

    kalan, silinecek = uuid4(), uuid4()
    await pool.execute(
        "INSERT INTO menu_stars (sender_id, menu_id, star_value) VALUES ($1,$2,5),($3,$2,1)",
        kalan, mid, silinecek,
    )
    await pool.execute(
        "INSERT INTO price_performance (sender_id, menu_id, price_performance_value) "
        "VALUES ($1,$2,8),($3,$2,2)",
        kalan, mid, silinecek,
    )
    await menu_repo.recompute_stats(pool, mid)

    await menu_repo.delete_menu_data(pool, silinecek, uuid4())   # KVKK hesap silme

    s = await pool.fetchrow(
        "SELECT count_star, average_star, count_price_performance, average_price_performance "
        "FROM menu_stats WHERE menu_id=$1", mid)
    assert s["count_star"] == 1 and abs(s["average_star"] - 5.0) < 1e-9
    assert s["count_price_performance"] == 1 and abs(s["average_price_performance"] - 8.0) < 1e-6
