"""
Auth akışı — kimlik doğrulamanın uçtan uca davranışı.

Buradaki testler C2'nin (SMTP'yi transaction dışına taşıma) güvenlik ağıdır:
o değişiklikten sonra bu dosya yeşil kalmalı.
"""

PASSWORD = "gizli123"
MAX_ATTEMPTS = 3          # services/auth/routers/auth.py ile aynı


async def register(client, email: str, role: str = "user"):
    return await client.post(
        "/auth/register", json={"email": email, "password": PASSWORD, "role": role}
    )


async def verify_and_login(client, sent_mails, email: str) -> dict:
    """register → verify → login. Dönen token sözlüğünü verir (yardımcı)."""
    await register(client, email)
    code = sent_mails[-1][1]
    await client.post("/auth/verify", json={"email": email, "code": code, "password": PASSWORD})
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
        "/auth/verify", json={"email": "yanliskod@ornek.com", "code": "000000", "password": PASSWORD}
    )
    assert resp.status_code == 400
    assert "deneme" in resp.json()["detail"].lower()


async def test_uc_yanlis_denemede_400_doner_ve_yeni_kod_gelir(auth_client, sent_mails):
    """3. yanlış denemede doğrulama BAŞARISIZ'dır → 400.

    Bu uç 200 dönerse çağıran taraf (mobil) mesaj metnine bakmadan "doğrulandı"
    sanar; ekranı geçer, sonra login 'önce e-postanı doğrula' der. Gerçekte yaşandı.
    """
    await register(auth_client, "ucyanlis@ornek.com")
    ilk_kod = sent_mails[-1][1]

    for _ in range(MAX_ATTEMPTS - 1):
        ara = await auth_client.post(
            "/auth/verify", json={"email": "ucyanlis@ornek.com", "code": "000000", "password": PASSWORD}
        )
        assert ara.status_code == 400

    ucuncu = await auth_client.post(
        "/auth/verify", json={"email": "ucyanlis@ornek.com", "code": "000000", "password": PASSWORD}
    )

    assert ucuncu.status_code == 400                  # 200 DEĞİL — doğrulanmadı
    assert len(sent_mails) == 2                       # yeni kod kuyruğa bırakıldı
    assert sent_mails[-1][1] != ilk_kod


async def test_uc_yanlis_sonrasi_yeni_kod_calisir_eski_calismaz(auth_client, sent_mails):
    """Yeni kod üretilince eski kod geçersizleşir."""
    await register(auth_client, "eskikod@ornek.com")
    eski_kod = sent_mails[-1][1]

    for _ in range(MAX_ATTEMPTS):
        await auth_client.post(
            "/auth/verify", json={"email": "eskikod@ornek.com", "code": "000000", "password": PASSWORD}
        )
    yeni_kod = sent_mails[-1][1]

    eski = await auth_client.post(
        "/auth/verify", json={"email": "eskikod@ornek.com", "code": eski_kod, "password": PASSWORD}
    )
    yeni = await auth_client.post(
        "/auth/verify", json={"email": "eskikod@ornek.com", "code": yeni_kod, "password": PASSWORD}
    )

    assert eski.status_code == 400        # eski kod artık geçmez
    assert yeni.status_code == 200        # yeni kod doğrular


async def test_dogru_kod_sonrasi_login_token_verir(auth_client, sent_mails):
    tokens = await verify_and_login(auth_client, sent_mails, "dogru@ornek.com")

    assert "access_token" in tokens
    assert "refresh_token" in tokens
    assert tokens["token_type"] == "bearer"


async def test_kod_tek_kullanimlik(auth_client, sent_mails):
    """Doğrulama başarılı olunca kod silinir; aynı kod ikinci kez geçmez."""
    await register(auth_client, "tekkullanim@ornek.com")
    kod = sent_mails[-1][1]
    body = {"email": "tekkullanim@ornek.com", "code": kod, "password": PASSWORD}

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


# ---------------------------------------------------------------------------
# C2 — mail kuyruğa bırakılır, SMTP transaction'ı bekletmez
# ---------------------------------------------------------------------------
async def test_resend_yeni_kod_kuyruga_birakir(auth_client, sent_mails):
    await register(auth_client, "resend@ornek.com")
    ilk_kod = sent_mails[-1][1]

    resp = await auth_client.post("/auth/resend", json={"email": "resend@ornek.com"})

    assert resp.status_code == 200
    assert len(sent_mails) == 2
    assert sent_mails[-1][1] != ilk_kod        # gerçekten YENİ kod üretildi


async def test_resend_ile_gelen_yeni_kod_gecerli(auth_client, sent_mails):
    """Kuyruktan giden kod DB'deki hash ile uyuşmalı (event ile DB tutarlı)."""
    await register(auth_client, "yenikod@ornek.com")
    await auth_client.post("/auth/resend", json={"email": "yenikod@ornek.com"})
    yeni_kod = sent_mails[-1][1]

    resp = await auth_client.post(
        "/auth/verify", json={"email": "yenikod@ornek.com", "code": yeni_kod, "password": PASSWORD}
    )
    assert resp.status_code == 200


async def test_kuyruk_erisilemezse_kayit_503(auth_client, kuyruk_bozuk):
    """(b) kararı: mail kuyruğa bırakılamıyorsa kullanıcıya hata döner.

    Sessizce 201 dönseydi kullanıcı kodu hiç alamaz, hesabı kilitli kalırdı.
    """
    resp = await register(auth_client, "kuyruksuz@ornek.com")
    assert resp.status_code == 503


async def test_503_sonrasi_kayit_tekrar_denenebilir(auth_client, monkeypatch, sent_mails):
    """503 alan kullanıcı birazdan tekrar kayıt olabilmeli.

    Kayıt satırı commit edildiği için ikinci denemede '409 zaten kayıtlı' ÇIKMAMALI:
    doğrulanmamış kaydın üstüne yazılır (claim_or_create_credential). (b) kararının
    kullanıcı için temiz bir çıkış yolu bırakması buna dayanıyor.

    Kuyruk YALNIZCA ilk çağrıda patlar; ikincisi normal çalışır.
    """
    from shared import event_bus as eb

    calisan_publish = eb.publish          # sent_mails'in yamalı hâli
    cagri_sayisi = {"n": 0}

    async def bir_kez_patla(stream, fields, **kwargs):
        cagri_sayisi["n"] += 1
        if cagri_sayisi["n"] == 1:
            raise ConnectionError("kuyruk Redis erişilemez")
        return await calisan_publish(stream, fields, **kwargs)

    monkeypatch.setattr(eb, "publish", bir_kez_patla)

    ilk = await register(auth_client, "tekrar@ornek.com")
    ikinci = await register(auth_client, "tekrar@ornek.com")

    assert ilk.status_code == 503
    assert ikinci.status_code == 201       # 409 DEĞİL
    assert len(sent_mails) == 1            # yalnızca ikinci deneme kuyruğa girdi
