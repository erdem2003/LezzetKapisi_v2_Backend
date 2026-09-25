"""
Faz 9 · F3 — istatistik paneli (canlıda Prometheus olmadan çalışan pano).

  - metrik(): toplam / dönem / önceki dönem / günlük seri doğru sayar.
  - Her servisin /internal/admin/sayilar ucu kendi DB'sinde çalışır.
  - /auth/admin/istatistik: diğer servisler düşükken hesap sayıları yine gelir, diğer
    bölümler None; eksik sonuç cache'lenmez.
"""

from uuid import uuid4


async def test_metrik_donem_ve_seri(auth_client):
    from services.auth.db import get_pool
    from shared.admin_sayilar import metrik
    pool = get_pool()
    for i, gun_once in enumerate([0, 0, 2, 10, 40]):
        await pool.execute(
            "INSERT INTO credentials (email, password_hash, role, created_at) "
            "VALUES ($1, 'x', 'user', now() - make_interval(days => $2))",
            f"m{i}@ornek.com", gun_once)
    m = await metrik(pool, "credentials", 7)
    assert m["toplam"] == 5 and m["donem"] == 3 and m["onceki"] == 1
    assert len(m["gunluk"]) == 7 and sum(m["gunluk"]) == 3 and m["gunluk"][-1] == 2


async def test_servis_sayilar_uclari(business_client, menu_client, message_client, user_client,
                                     internal_headers):
    for client, yol, anahtar in [(business_client, "business-api", "yorum"),
                                 (menu_client, "menu-api", "yemek_yorumu"),
                                 (message_client, "message-api", "mesaj"),
                                 (user_client, "user-api", "profil")]:
        r = await client.get(f"/{yol}/internal/admin/sayilar", params={"gun": 30},
                             headers=internal_headers)
        assert r.status_code == 200, (yol, r.text)
        assert r.json()[anahtar]["toplam"] == 0 and len(r.json()[anahtar]["gunluk"]) == 30
        assert (await client.get(f"/{yol}/internal/admin/sayilar")).status_code in (401, 403)


async def test_istatistik_servis_dusukken_kismi(auth_client, auth_header, monkeypatch):
    from shared import cache
    yazilan = []

    async def get_json(k):
        return None

    async def set_json(k, v, ttl):
        yazilan.append(k)

    monkeypatch.setattr(cache, "get_json", get_json)
    monkeypatch.setattr(cache, "set_json", set_json)

    r = await auth_client.get("/auth/admin/istatistik", params={"gun": 7},
                              headers=auth_header(uuid4(), "admin"))
    assert r.status_code == 200
    d = r.json()
    assert d["hesap"]["kayit"]["toplam"] == 0 and d["isletme"] is None
    assert yazilan == []                                  # eksik sonuç cache'lenmedi

    r = await auth_client.get("/auth/admin/istatistik", headers=auth_header(uuid4(), "user"))
    assert r.status_code == 403
