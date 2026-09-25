"""
Faz 9 · F4 — şüpheli etkinlik uyarıları.

  - Aynı IP özetinden eşik kadar kayıt → "ayni_ip" uyarısı; eşik altı → yok.
  - Üç servisin şikâyet sinyalleri toplanır; eşik aşılınca "cok_sikayet".
  - Yıldız bombardımanı ve çekilişte aynı ağ sinyalden uyarıya çevrilir.
  - Karar verilen uyarı listeden düşer ve denetime yazılır.
  - Servisler düşükse IP kuralı yine çalışır, eksik servisler bildirilir.
  - Servislerin /sinyaller uçları kendi DB'sinde çalışır.
"""

from uuid import uuid4

import pytest


@pytest.fixture
def denetim_kutusu(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(admin_id, islem, hedef_tur, hedef_id, ayrinti=None):
        kutu.append((islem, hedef_id))

    monkeypatch.setattr(eb, "denetim_kaydi", sahte)
    return kutu


async def _hesap(pool, email, ip_hash=None, role="user"):
    return await pool.fetchval(
        "INSERT INTO credentials (email, password_hash, role, kayit_ip_hash, kayit_ip_at) "
        "VALUES ($1, 'x', $2, $3, now()) RETURNING id", email, role, ip_hash)


async def test_ayni_ip_ve_servis_dusuk(auth_client, auth_header, denetim_kutusu):
    from services.auth.db import get_pool
    pool = get_pool()
    for i in range(3):
        await _hesap(pool, f"ip{i}@ornek.com", "a" * 64)
    for i in range(2):                                    # eşik altı grup
        await _hesap(pool, f"diger{i}@ornek.com", "b" * 64)

    admin = auth_header(uuid4(), "admin")
    r = await auth_client.get("/auth/admin/uyarilar", headers=admin)
    assert r.status_code == 200
    d = r.json()
    assert set(d["eksik_servisler"]) == {"business", "menu", "message"}
    assert [u["tur"] for u in d["uyarilar"]] == ["ayni_ip"]
    anahtar = d["uyarilar"][0]["anahtar"]
    assert anahtar.endswith(":3")

    r = await auth_client.post(f"/auth/admin/uyarilar/{anahtar}/karar",
                               json={"karar": "yok_say"}, headers=admin)
    assert r.status_code == 204
    assert denetim_kutusu == [("uyari_yok_say", anahtar)]
    assert (await auth_client.get("/auth/admin/uyarilar", headers=admin)).json()["uyarilar"] == []

    # grup büyürse (4. hesap) yeni anahtarla geri gelir
    await _hesap(pool, "ip3@ornek.com", "a" * 64)
    d = (await auth_client.get("/auth/admin/uyarilar", headers=admin)).json()
    assert [u["anahtar"].endswith(":4") for u in d["uyarilar"]] == [True]

    r = await auth_client.post(f"/auth/admin/uyarilar/{anahtar}/karar",
                               json={"karar": "sil"}, headers=admin)
    assert r.status_code == 422


async def test_sinyallerden_uyari(auth_client, auth_header, monkeypatch, denetim_kutusu):
    from services.auth.db import get_pool
    from services.auth.routers import admin as admin_router
    pool = get_pool()
    sikayetli = str(await _hesap(pool, "sikayetli@ornek.com"))
    az = str(await _hesap(pool, "az@ornek.com"))
    k1 = str(await _hesap(pool, "k1@ornek.com", "c" * 64))
    k2 = str(await _hesap(pool, "k2@ornek.com", "c" * 64))
    k3 = str(await _hesap(pool, "k3@ornek.com", "d" * 64))
    isletme, cekilis = str(uuid4()), str(uuid4())

    async def sahte_ic_get(client, url, params=None):
        if url.endswith("/business-api/internal/admin/sinyaller"):
            return {"yildiz_bombardimani": [{"business_id": isletme, "ad": "Kebapçı",
                                             "dusuk_24s": 14, "gunluk_ort": 0.2}],
                    "sikayet": [{"sender_id": sikayetli, "sayi": 1}, {"sender_id": az, "sayi": 2}],
                    "cekilis": [{"cekilis_id": cekilis, "odul": "Lahmacun", "isletme": "Kebapçı",
                                 "katilimcilar": [k1, k2, k3]}]}
        if url.endswith("/menu-api/internal/admin/sinyaller"):
            return {"sikayet": [{"sender_id": sikayetli, "sayi": 1}]}
        if url.endswith("/message-api/internal/admin/sinyaller"):
            return {"sikayet": [{"sender_id": sikayetli, "sayi": 1}]}
        return []                                           # ad sorguları

    monkeypatch.setattr(admin_router, "_ic_get", sahte_ic_get)
    d = (await auth_client.get("/auth/admin/uyarilar", headers=auth_header(uuid4(), "admin"))).json()
    assert d["eksik_servisler"] == []
    turler = {u["tur"]: u for u in d["uyarilar"]}
    assert set(turler) == {"yildiz_bombardimani", "cok_sikayet", "cekiliste_ayni_ip"}
    assert turler["cok_sikayet"]["hedef_id"] == sikayetli          # az (2) eşik altında
    assert turler["cok_sikayet"]["kanit"] == {"yorum": 1, "yemek_yorumu": 1, "mesaj": 1}
    assert sorted(turler["cekiliste_ayni_ip"]["kanit"]["hesaplar"]) == sorted([k1, k2])
    assert turler["yildiz_bombardimani"]["hedef_id"] == isletme


async def test_servis_sinyal_uclari(business_client, menu_client, message_client, internal_headers):
    r = await business_client.get("/business-api/internal/admin/sinyaller", headers=internal_headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"yildiz_bombardimani": [], "sikayet": [], "cekilis": []}
    for client, yol in [(menu_client, "menu-api"), (message_client, "message-api")]:
        r = await client.get(f"/{yol}/internal/admin/sinyaller", headers=internal_headers)
        assert r.status_code == 200 and r.json() == {"sikayet": []}, r.text


async def test_yildiz_bombardimani_sql(business_client, internal_headers):
    """Eşik (3) ve kat (3×) birlikte: sakin işletme yakalanır, zaten hep düşük puan alan değil."""
    from services.business.db import get_pool
    bp = get_pool()
    hedef, sakin_degil = uuid4(), uuid4()
    for bid, ad in [(hedef, "Hedef"), (sakin_degil, "Hep Kotu")]:
        await bp.execute(
            "INSERT INTO businesses (business_id, business_name, business_name_lower, city, district, "
            "address, latitude, longitude, location) VALUES ($1, $2, lower($2), '34', 'Kadıköy', "
            "'x', 41, 29, ST_MakePoint(29, 41)::geography)", bid, ad)
    for _ in range(3):                                   # ikisine de son 24 saatte 3 düşük oy
        for bid in (hedef, sakin_degil):
            await bp.execute("INSERT INTO business_stars (sender_id, business_id, star_value) "
                             "VALUES ($1, $2, 1)", uuid4(), bid)
    for _ in range(60):                                  # "Hep Kotu": 30 günde 60 → ort 2/gün
        await bp.execute("INSERT INTO business_stars (sender_id, business_id, star_value, updated_at) "
                         "VALUES ($1, $2, 0.5, now() - interval '5 days')", uuid4(), sakin_degil)
    r = await business_client.get("/business-api/internal/admin/sinyaller",
                                  params={"yildiz_esik": 3, "yildiz_kat": 3}, headers=internal_headers)
    assert [b["business_id"] for b in r.json()["yildiz_bombardimani"]] == [str(hedef)]
