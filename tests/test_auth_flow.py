"""
Auth akışı — kimlik doğrulamanın uçtan uca davranışı.

Buradaki testler C2'nin (SMTP'yi transaction dışına taşıma) güvenlik ağıdır:
o değişiklikten sonra bu dosya yeşil kalmalı.
"""

PASSWORD = "gizli123"


async def register(client, email: str, role: str = "user"):
    return await client.post(
        "/auth/register", json={"email": email, "password": PASSWORD, "role": role}
    )


async def verify_and_login(client, sent_mails, email: str) -> dict:
    """register → verify → login. Dönen token sözlüğünü verir (yardımcı)."""
    await register(client, email)
    code = sent_mails[-1][1]
    await client.post("/auth/verify", json={"email": email, "code": code})
    resp = await client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return resp.json()


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------
async def test_register_dogrulama_kodu_gonderir(auth_client, sent_mails):
    resp = await register(auth_client, "yeni@ornek.com")

    assert resp.status_code == 201
    assert len(sent_mails) == 1
    gonderilen_adres, kod = sent_mails[0]
    assert gonderilen_adres == "yeni@ornek.com"
    assert kod.isdigit() and len(kod) == 6      # 6 haneli, baştaki sıfırlar korunur


async def test_dogrulanmadan_login_403(auth_client, sent_mails):
    """E-posta doğrulanmadan giriş yapılamaz (email_verified şartı)."""
    await register(auth_client, "dogrulanmamis@ornek.com")

    resp = await auth_client.post(
        "/auth/login", json={"email": "dogrulanmamis@ornek.com", "password": PASSWORD}
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
async def test_yanlis_kod_deneme_hakkini_azaltir(auth_client, sent_mails):
    await register(auth_client, "yanliskod@ornek.com")

    resp = await auth_client.post(
        "/auth/verify", json={"email": "yanliskod@ornek.com", "code": "000000"}
    )
    assert resp.status_code == 400
    assert "deneme" in resp.json()["detail"].lower()


async def test_dogru_kod_sonrasi_login_token_verir(auth_client, sent_mails):
    tokens = await verify_and_login(auth_client, sent_mails, "dogru@ornek.com")

    assert "access_token" in tokens
    assert "refresh_token" in tokens
    assert tokens["token_type"] == "bearer"


async def test_kod_tek_kullanimlik(auth_client, sent_mails):
    """Doğrulama başarılı olunca kod silinir; aynı kod ikinci kez geçmez."""
    await register(auth_client, "tekkullanim@ornek.com")
    kod = sent_mails[-1][1]
    body = {"email": "tekkullanim@ornek.com", "code": kod}

    ilk = await auth_client.post("/auth/verify", json=body)
    ikinci = await auth_client.post("/auth/verify", json=body)

    assert ilk.status_code == 200
    # Zaten doğrulanmış → 200 ama "zaten doğrulanmış" mesajı; yeniden doğrulama YOK
    assert "zaten" in ikinci.json()["message"].lower()


# ---------------------------------------------------------------------------
# refresh / logout
# ---------------------------------------------------------------------------
async def test_refresh_yeni_access_token_verir(auth_client, sent_mails):
    tokens = await verify_and_login(auth_client, sent_mails, "refresh@ornek.com")

    resp = await auth_client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )

    assert resp.status_code == 200
    assert "access_token" in resp.json()


async def test_logout_refresh_tokeni_iptal_eder(auth_client, sent_mails):
    tokens = await verify_and_login(auth_client, sent_mails, "logout@ornek.com")
    refresh = tokens["refresh_token"]

    await auth_client.post("/auth/logout", json={"refresh_token": refresh})
    resp = await auth_client.post("/auth/refresh", json={"refresh_token": refresh})

    assert resp.status_code == 401       # iptal edilmiş token kabul edilmez


async def test_gecersiz_refresh_token_401(auth_client):
    resp = await auth_client.post("/auth/refresh", json={"refresh_token": "uydurma"})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# e-posta sahiplenme (squatting) koruması
# ---------------------------------------------------------------------------
async def test_dogrulanmis_eposta_tekrar_kaydedilemez(auth_client, sent_mails):
    await verify_and_login(auth_client, sent_mails, "sahipli@ornek.com")

    resp = await register(auth_client, "sahipli@ornek.com")

    assert resp.status_code == 409


async def test_dogrulanmamis_eposta_uzerine_yeniden_kayit_olur(auth_client, sent_mails):
    """Doğrulanmamış kayıt sahiplenilmemiş sayılır — üstüne yazılabilir."""
    await register(auth_client, "bekleyen@ornek.com")

    resp = await register(auth_client, "bekleyen@ornek.com")

    assert resp.status_code == 201
    assert len(sent_mails) == 2      # ikinci kayıt yeni kod gönderdi
