"""
User servisi — profilde şehir (il plakası).

Profil tamamlamada seçilen il kaydedilir, /users/me ile geri okunur, PATCH ile değişir.
Biçim iki hane ("06"); il adı istemcide /geo/cities'ten çözülür (il listesi business_db'de).
"""

from uuid import uuid4


async def test_profil_sehirle_olusur_ve_me_ile_okunur(user_client, auth_header):
    uid = str(uuid4())
    h = auth_header(uid, role="user")
    resp = await user_client.post(
        "/user-api/users", json={"username": "ankarali", "city": "06"}, headers=h)
    assert resp.status_code == 201, resp.text
    assert resp.json()["city"] == "06"

    me = await user_client.get("/user-api/users/me", headers=h)
    assert me.status_code == 200
    assert me.json()["city"] == "06"


async def test_sehir_opsiyonel(user_client, auth_header):
    """Eski mobil sürüm şehir göndermez; profil yine oluşur, city null döner."""
    uid = str(uuid4())
    resp = await user_client.post(
        "/user-api/users", json={"username": "sehirsiz"}, headers=auth_header(uid, role="user"))
    assert resp.status_code == 201, resp.text
    assert resp.json()["city"] is None


async def test_patch_sehri_degistirir_digerlerine_dokunmaz(user_client, auth_header):
    uid = str(uuid4())
    h = auth_header(uid, role="user")
    await user_client.post(
        "/user-api/users", json={"username": "tasinan", "gender": "Kadın", "city": "06"}, headers=h)

    resp = await user_client.patch(f"/user-api/users/{uid}", json={"city": "34"}, headers=h)
    assert resp.status_code == 200, resp.text
    assert resp.json()["city"] == "34"
    assert resp.json()["gender"] == "Kadın"

    # Şehir gönderilmeyen PATCH mevcut şehri silmez.
    resp = await user_client.patch(f"/user-api/users/{uid}", json={"gender": "Erkek"}, headers=h)
    assert resp.json()["city"] == "34"


async def test_gecersiz_plaka_reddedilir(user_client, auth_header):
    """İl adı ya da tek hane değil, iki haneli plaka beklenir."""
    h = auth_header(str(uuid4()), role="user")
    for kotu in ("Ankara", "6", "006"):
        resp = await user_client.post(
            "/user-api/users", json={"username": f"kotu{kotu}", "city": kotu}, headers=h)
        assert resp.status_code == 422, (kotu, resp.text)
