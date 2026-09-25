"""
User servisi — kullanıcı adıyla arama (Faz 8 / #63).

Arkadaş ekleme ekranının tek giriş kapısı burasıdır. Üç şeyi koruyoruz:
rota sırası (`/users/search` bir UUID sanılmamalı), kendini sonuçta görmemek ve
LIKE joker karakterlerinin kullanıcıdan gelen metinle çalışmaması.
"""

from uuid import uuid4


async def _profil(client, auth_header, user_id, username):
    resp = await client.post(
        "/user-api/users",
        json={"username": username},
        headers=auth_header(user_id, role="user"),
    )
    assert resp.status_code in (200, 201), resp.text


async def test_onek_aramasi_bulur(user_client, auth_header):
    """'eli' → 'elif_gezgin'. Önek araması: username_lower indeksini kullanır."""
    elif_id, arayan = str(uuid4()), str(uuid4())
    await _profil(user_client, auth_header, elif_id, "elif_gezgin")
    await _profil(user_client, auth_header, arayan, "arayan_kisi")

    resp = await user_client.get(
        "/user-api/users/search?q=eli", headers=auth_header(arayan, role="user")
    )
    assert resp.status_code == 200
    assert [r["username"] for r in resp.json()] == ["elif_gezgin"]
    # Arama sonucunda yalnız herkese açık alanlar döner.
    assert set(resp.json()[0]) == {"user_id", "username", "profile_photo"}


async def test_buyuk_kucuk_harf_farketmez(user_client, auth_header):
    kisi, arayan = str(uuid4()), str(uuid4())
    await _profil(user_client, auth_header, kisi, "Mert_Tadimci")
    await _profil(user_client, auth_header, arayan, "arayan2")

    resp = await user_client.get(
        "/user-api/users/search?q=MERT", headers=auth_header(arayan, role="user")
    )
    assert [r["username"] for r in resp.json()] == ["Mert_Tadimci"]


async def test_kendini_sonucta_gormez(user_client, auth_header):
    """Kendine arkadaşlık isteği gönderilemiyor; arama sonucunda da yer almaz."""
    kisi = str(uuid4())
    await _profil(user_client, auth_header, kisi, "zeynep_mutfakta")

    resp = await user_client.get(
        "/user-api/users/search?q=zeynep", headers=auth_header(kisi, role="user")
    )
    assert resp.json() == []


async def test_joker_karakter_tum_listeyi_getirmez(user_client, auth_header):
    """'%b' yazan kullanıcı herkesi listeleyemez — desen kaçışlanır.

    Tek karakterlik '%' zaten min_length=2'ye takılır; burada sınanan şey joker
    karakterin SQL'e joker olarak geçmemesi."""
    kisi, arayan = str(uuid4()), str(uuid4())
    await _profil(user_client, auth_header, kisi, "burak_obur")
    await _profil(user_client, auth_header, arayan, "arayan3")

    resp = await user_client.get(
        "/user-api/users/search?q=%25b", headers=auth_header(arayan, role="user")
    )
    assert resp.json() == []


async def test_isletme_hesabi_kullanici_arayamaz(user_client, auth_header):
    """İşletmenin kullanıcı dizininde gezmesi için bir sebep yok (403)."""
    resp = await user_client.get(
        "/user-api/users/search?q=eli", headers=auth_header(str(uuid4()), role="business")
    )
    assert resp.status_code == 403


async def test_tek_harf_aramasi_reddedilir(user_client, auth_header):
    """min_length=2: tek harf bütün dizini dökmeye yaklaşır."""
    resp = await user_client.get(
        "/user-api/users/search?q=e", headers=auth_header(str(uuid4()), role="user")
    )
    assert resp.status_code == 422
