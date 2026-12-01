"""
Test raporu #14 — profildeki "Doğrulanmış oy" menü oylarını da saymalı.
Eskiden yalnız business_stars sayılıyordu; "Değerlendirme" ise iki kaynağı topluyordu.
"""

from uuid import uuid4


async def test_menu_dogrulanmis_oy_sayilir(menu_client):
    from services.menu import db
    from services.menu.repository import menu_repo

    pool = db.get_pool()
    kullanici, m1, m2 = uuid4(), uuid4(), uuid4()
    for mid in (m1, m2):
        await pool.execute(
            "INSERT INTO menu_items (menu_id, business_id, food_name, food_price) VALUES ($1,$2,'T',10)",
            mid, uuid4(),
        )
    await pool.execute(
        "INSERT INTO menu_stars (sender_id, menu_id, star_value, verification_level) "
        "VALUES ($1,$2,4,2),($1,$3,3,0)",
        kullanici, m1, m2,
    )

    sonuc = await menu_repo.user_activity(pool, kullanici)
    assert sonuc["oy"] == 2
    assert sonuc["dogrulanmis_oy"] == 1
