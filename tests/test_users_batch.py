"""
Test raporu #15 — yorum yazarları tek istekte: GET /user-api/users/batch.
"""

from uuid import uuid4


async def _kullanici(pool, ad: str):
    uid = uuid4()
    await pool.execute(
        "INSERT INTO users (user_id, username, username_lower) VALUES ($1, $2, lower($2))", uid, ad,
    )
    return uid


async def test_batch_bilinenleri_doner_bilinmeyenleri_atlar(user_client, auth_header):
    from services.user import db

    pool = db.get_pool()
    a = await _kullanici(pool, "batch_a")
    b = await _kullanici(pool, "batch_b")
    yok = uuid4()   # işletme hesabı / silinmiş hesap gibi

    r = await user_client.get(f"/user-api/users/batch?ids={a},{b},{yok}",
                              headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200, r.text
    adlar = {x["user_id"]: x["username"] for x in r.json()}
    assert adlar == {str(a): "batch_a", str(b): "batch_b"}
    assert set(r.json()[0]) == {"user_id", "username", "profile_photo"}   # yalnız herkese açık alanlar


async def test_batch_kimliksiz_cagrilamaz(user_client):
    r = await user_client.get(f"/user-api/users/batch?ids={uuid4()}")
    assert r.status_code == 401


async def test_batch_gecersiz_id_422(user_client, auth_header):
    r = await user_client.get("/user-api/users/batch?ids=batch", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 422


async def test_tekil_profil_ucu_bozulmadi(user_client, auth_header):
    from services.user import db

    a = await _kullanici(db.get_pool(), "tekil_a")
    r = await user_client.get(f"/user-api/users/{a}", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 200 and r.json()["username"] == "tekil_a"
