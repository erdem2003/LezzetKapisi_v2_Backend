"""
Faz 10 · F1 — çalışan hesapları (auth tarafı).

  - İç uçla oluşturulan çalışan doğrulanmış gelir, ilk girişte şifre değiştirmesi istenir.
  - Token `biz` (işletme) ve `sd` (şifre değiştir) taşır; şifre değişince `sd` kalkar.
  - Aynı e-posta 409; işletme olmayan hesaba çalışan açılamaz.
  - Silme yalnız doğru işletmeyle olur; silinince giriş 401 ve eldeki token düşer.
  - İşletme hesabı silinince çalışanları da gider; çalışan kendi hesabını silemez.
  - Kayıt formundan employee rolü alınamaz.
"""

from uuid import uuid4

import pytest

from shared.config import BaseConfig
from shared.jwt_utils import decode_access_token

SIFRE = "gecici123"


@pytest.fixture
def aski_redis(monkeypatch):
    from shared import event_bus as eb
    bayraklar: dict = {}

    async def isaretle(kimlik, ttl_sn):
        bayraklar[kimlik] = ttl_sn

    async def askida_mi(kimlik):
        return kimlik in bayraklar

    monkeypatch.setattr(eb, "aski_isaretle", isaretle)
    monkeypatch.setattr(eb, "askida_mi", askida_mi)
    return bayraklar


async def _isletme(pool, email="isletme@ornek.com"):
    from services.auth.security import hash_password
    return await pool.fetchval(
        "INSERT INTO credentials (email, password_hash, role, email_verified) "
        "VALUES ($1, $2, 'business', true) RETURNING id", email, hash_password(SIFRE))


async def _calisan(auth_client, internal_headers, isletme_id, email="garson@ornek.com"):
    r = await auth_client.post("/auth/internal/calisan", headers=internal_headers,
                               json={"email": email, "password": SIFRE, "isletme_id": str(isletme_id)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _giris(auth_client, email, sifre=SIFRE):
    return await auth_client.post("/auth/login", json={"email": email, "password": sifre})


async def test_ilk_giris_sifre_degistirme(auth_client, internal_headers, aski_redis):
    from services.auth.db import get_pool
    isletme = await _isletme(get_pool())
    calisan = await _calisan(auth_client, internal_headers, isletme)

    r = await _giris(auth_client, "garson@ornek.com")
    assert r.status_code == 200 and r.json()["sifre_degismeli"] is True
    p = decode_access_token(r.json()["access_token"], BaseConfig)
    assert p == {"user_id": calisan, "role": "employee", "isletme_id": str(isletme), "sifre_degismeli": True}

    bas = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r2 = await auth_client.post("/auth/sifre-degistir", headers=bas,
                                json={"eski_sifre": "yanlis1", "yeni_sifre": "yenisifre1"})
    assert r2.status_code == 403
    r2 = await auth_client.post("/auth/sifre-degistir", headers=bas,
                                json={"eski_sifre": SIFRE, "yeni_sifre": "yenisifre1"})
    assert r2.status_code == 200
    assert decode_access_token(r2.json()["access_token"], BaseConfig)["sifre_degismeli"] is False
    # eski oturumun refresh'i kapandı
    r3 = await auth_client.post("/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})
    assert r3.status_code == 401
    r4 = await _giris(auth_client, "garson@ornek.com", "yenisifre1")
    assert r4.status_code == 200 and r4.json()["sifre_degismeli"] is False


async def test_olusturma_kurallari(auth_client, internal_headers):
    from services.auth.db import get_pool
    pool = get_pool()
    isletme = await _isletme(pool)
    await _calisan(auth_client, internal_headers, isletme)
    r = await auth_client.post("/auth/internal/calisan", headers=internal_headers,
                               json={"email": "garson@ornek.com", "password": SIFRE, "isletme_id": str(isletme)})
    assert r.status_code == 409
    kullanici = await pool.fetchval(
        "INSERT INTO credentials (email, password_hash, role) VALUES ('k@ornek.com','x','user') RETURNING id")
    r = await auth_client.post("/auth/internal/calisan", headers=internal_headers,
                               json={"email": "b@ornek.com", "password": SIFRE, "isletme_id": str(kullanici)})
    assert r.status_code == 404
    r = await auth_client.post("/auth/internal/calisan",
                               json={"email": "c@ornek.com", "password": SIFRE, "isletme_id": str(isletme)})
    assert r.status_code in (401, 403)                       # iç token yok
    r = await auth_client.post("/auth/register",
                               json={"email": "e@ornek.com", "password": SIFRE, "role": "employee"})
    assert r.status_code == 422


async def test_silme_yalniz_kendi_isletmesi(auth_client, internal_headers, aski_redis):
    from services.auth.db import get_pool
    pool = get_pool()
    isletme = await _isletme(pool)
    baska = await _isletme(pool, "baska@ornek.com")
    calisan = await _calisan(auth_client, internal_headers, isletme)

    r = await auth_client.delete(f"/auth/internal/calisan/{calisan}", headers=internal_headers,
                                 params={"isletme_id": str(baska)})
    assert r.status_code == 204 and aski_redis == {}
    assert (await _giris(auth_client, "garson@ornek.com")).status_code == 200

    r = await auth_client.delete(f"/auth/internal/calisan/{calisan}", headers=internal_headers,
                                 params={"isletme_id": str(isletme)})
    assert r.status_code == 204 and calisan in aski_redis
    assert (await _giris(auth_client, "garson@ornek.com")).status_code == 401


async def test_sifre_sifirlama(auth_client, internal_headers, aski_redis):
    from services.auth.db import get_pool
    isletme = await _isletme(get_pool())
    calisan = await _calisan(auth_client, internal_headers, isletme)
    r = await auth_client.post(f"/auth/internal/calisan/{calisan}/sifre", headers=internal_headers,
                               params={"isletme_id": str(isletme)}, json={"password": "sifirlandi1"})
    assert r.status_code == 204 and aski_redis == {}
    r = await _giris(auth_client, "garson@ornek.com", "sifirlandi1")
    assert r.status_code == 200 and r.json()["sifre_degismeli"] is True
    r = await auth_client.post(f"/auth/internal/calisan/{uuid4()}/sifre", headers=internal_headers,
                               params={"isletme_id": str(isletme)}, json={"password": "sifirlandi1"})
    assert r.status_code == 404


async def test_isletme_silinince_calisanlar_gider(auth_client, internal_headers, aski_redis):
    from services.auth.db import get_pool
    pool = get_pool()
    isletme = await _isletme(pool)
    calisan = await _calisan(auth_client, internal_headers, isletme)

    # çalışan kendi hesabını silemez
    r = await _giris(auth_client, "garson@ornek.com")
    r = await auth_client.request("DELETE", "/auth/account", json={"password": SIFRE},
                                  headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert r.status_code == 403

    r = await _giris(auth_client, "isletme@ornek.com")
    r = await auth_client.request("DELETE", "/auth/account", json={"password": SIFRE},
                                  headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert r.status_code == 200
    assert await pool.fetchval("SELECT count(*) FROM credentials WHERE id = $1", __import__("uuid").UUID(calisan)) == 0
    assert calisan in aski_redis
