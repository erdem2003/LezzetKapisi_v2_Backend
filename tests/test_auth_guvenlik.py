"""
Güvenlik denetimi (2026-09-25) bulgularının regresyon testleri.

  A1 — doğrulanmamış hesaba yeniden kayıtla hesap ele geçirme
  A2 — auth uçlarında hız sınırı (canlıda nginx yok, sınır uygulamada)
  A3 — doğrulama kodu log/DLQ'ya düz metin düşmez
  A4 — aynı refresh token'la eşzamanlı iki yenileme iki zincir doğurmaz
"""

import asyncio

import pytest_asyncio

PASSWORD = "gizli123"
SALDIRGAN = "saldirgan123"


async def kayit(client, email, sifre=PASSWORD):
    return await client.post("/auth/register", json={"email": email, "password": sifre, "role": "user"})


async def dogrula(client, email, kod, sifre=PASSWORD):
    return await client.post("/auth/verify", json={"email": email, "code": kod, "password": sifre})


# ---------------------------------------------------------------------------
# A1 — hesap ele geçirme
# ---------------------------------------------------------------------------
async def test_saldirgan_yeniden_kayitla_hesabi_ele_geciremez(auth_client, sent_mails):
    """Kurban kayıt olur, saldırgan aynı e-postaya KENDİ şifresiyle yeniden kayıt olur.
    Kurban e-postasına gelen kodu KENDİ şifresiyle girer → doğrulama GEÇMEZ; hesap
    saldırganın şifresiyle doğrulanamaz. Eski davranışta bu 200 dönüyor ve hesap
    saldırganın şifresiyle doğrulanıyordu."""
    email = "kurban@ornek.com"
    await kayit(auth_client, email)                      # kurban
    await kayit(auth_client, email, SALDIRGAN)           # saldırgan şifreyi ezer
    kod = sent_mails[-1][1]                              # kod KURBANIN e-postasına gider

    r = await dogrula(auth_client, email, kod)           # kurban kendi şifresiyle
    assert r.status_code == 400

    # Saldırganın şifresi doğrulanmamış hesaba giriş yapamaz.
    giris = await auth_client.post("/auth/login", json={"email": email, "password": SALDIRGAN})
    assert giris.status_code == 403

    # Kurban yeniden kayıt olunca hesabını geri alır (squatting'e karşı eski koruma sürer).
    await kayit(auth_client, email)
    r = await dogrula(auth_client, email, sent_mails[-1][1])
    assert r.status_code == 200
    giris = await auth_client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert giris.status_code == 200


async def test_dogru_kod_yanlis_sifreyle_gecmez(auth_client, sent_mails):
    await kayit(auth_client, "sifre@ornek.com")
    r = await dogrula(auth_client, "sifre@ornek.com", sent_mails[-1][1], "baskasifre")
    assert r.status_code == 400
    assert "şifre" in r.json()["detail"].lower()


async def test_yeniden_kayit_gonderim_sinirini_sifirlamaz(auth_client, sent_mails):
    """Eskiden her kayıt resend_count'u sıfırlıyordu → sınırsız kod/mail."""
    # İlk kod + MAX_RESEND (5) yeniden gönderim = 6 kod; 7. kayıt denemesi reddedilir.
    kodlar = [(await kayit(auth_client, "bomba@ornek.com")).status_code for _ in range(7)]
    assert kodlar[:6] == [201] * 6
    assert kodlar[6] == 429


# ---------------------------------------------------------------------------
# A2 — hız sınırı (cache Redis'i gerekir; testte elle açılır)
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def sinir_acik():
    from shared import cache
    from services.auth.config import settings

    istemci = await cache.init_cache(settings.redis_cache_url)
    anahtarlar = [k async for k in istemci.scan_iter("rl:auth_*")]
    if anahtarlar:
        await istemci.delete(*anahtarlar)
    try:
        yield
    finally:
        anahtarlar = [k async for k in istemci.scan_iter("rl:auth_*")]
        if anahtarlar:
            await istemci.delete(*anahtarlar)
        await cache.close_cache()


async def test_login_eposta_basina_sinirli(auth_client, sent_mails, sinir_acik):
    kodlar = []
    for _ in range(11):                                  # login_eposta: 10 / 15 dk
        r = await auth_client.post("/auth/login", json={"email": "deneme@ornek.com", "password": "x"})
        kodlar.append(r.status_code)
    assert kodlar[:10] == [401] * 10
    assert kodlar[10] == 429
    assert r.headers.get("retry-after") == "900"


async def test_verify_kaba_kuvvete_kapali(auth_client, sent_mails, sinir_acik):
    await kayit(auth_client, "kaba@ornek.com")
    kodlar = [
        (await dogrula(auth_client, "kaba@ornek.com", f"{i:06d}")).status_code
        for i in range(11)                               # verify_eposta: 10 / saat
    ]
    assert kodlar[-1] == 429


# ---------------------------------------------------------------------------
# A3 — sırlar log/DLQ'ya düşmez
# ---------------------------------------------------------------------------
def test_maskele_sir_alanlarini_gizler():
    from shared.consumer import maskele

    m = maskele({"type": "mail.verification", "email": "a@b.com", "code": "123456",
                 "reset_token": "x"})
    assert m["code"] == "***" and m["reset_token"] == "***"
    assert m["email"] == "a@b.com" and m["type"] == "mail.verification"


# ---------------------------------------------------------------------------
# A4 — eşzamanlı yenileme yarışı
# ---------------------------------------------------------------------------
async def test_eszamanli_ayni_refresh_iki_zincir_dogurmaz(auth_client, sent_mails):
    await kayit(auth_client, "yaris@ornek.com")
    await dogrula(auth_client, "yaris@ornek.com", sent_mails[-1][1])
    tok = (await auth_client.post(
        "/auth/login", json={"email": "yaris@ornek.com", "password": PASSWORD})).json()

    a, b = await asyncio.gather(
        auth_client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}),
        auth_client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}),
    )
    # Asıl değişmez: İKİ AYRI zincir doğmamalı. #20'den sonra ikinci istek (istemcinin
    # bağlantı tekrarı) da 200 alabilir, ama YALNIZ aynı ardılı — yani tek zincir.
    basarili = [r.json()["refresh_token"] for r in (a, b) if r.status_code == 200]
    assert len(set(basarili)) <= 1
