"""
Faz 9 · F2 — kullanıcı yönetimi + askıya alma.

  - Askıya alınan hesap: login 403, eldeki access token 403 (Redis bayrağı), refresh 401.
  - Geri açınca giriş yeniden olur; bayrak silinir.
  - Admin, admin hesabını askıya alamaz (404).
  - Kayıtta IP düz değil HMAC özeti olarak yazılır.
  - Arama e-posta önekiyle bulur; detay, diğer servisler düşükken de açılır (sayılar None).
  - Her karar denetim kuyruğuna düşer.
"""

from uuid import uuid4

import pytest

from tests.test_auth_flow import PASSWORD, verify_and_login


@pytest.fixture
def aski_redis(monkeypatch):
    """Kuyruk Redis'i yerine bellek içi sözlük (askida:{id} bayrakları)."""
    from shared import event_bus as eb
    bayraklar: dict[str, int | None] = {}

    async def isaretle(kimlik, ttl_sn):
        bayraklar[kimlik] = ttl_sn

    async def kaldir(kimlik):
        bayraklar.pop(kimlik, None)

    async def askida_mi(kimlik):
        return kimlik in bayraklar

    monkeypatch.setattr(eb, "aski_isaretle", isaretle)
    monkeypatch.setattr(eb, "aski_kaldir", kaldir)
    monkeypatch.setattr(eb, "askida_mi", askida_mi)
    return bayraklar


@pytest.fixture
def denetim_kutusu(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(admin_id, islem, hedef_tur, hedef_id, ayrinti=None):
        kutu.append((islem, hedef_id, ayrinti))

    monkeypatch.setattr(eb, "denetim_kaydi", sahte)
    return kutu


async def test_askiya_alma_uc_katmani_da_keser(auth_client, auth_header, sent_mails,
                                               aski_redis, denetim_kutusu):
    email = "aski@ornek.com"
    tokenlar = await verify_and_login(auth_client, sent_mails, email)
    from services.auth.db import get_pool
    kimlik = str(await get_pool().fetchval("SELECT id FROM credentials WHERE email = $1", email))
    admin = auth_header(uuid4(), "admin")

    r = await auth_client.post(f"/auth/admin/kullanicilar/{kimlik}/askiya-al",
                               json={"sure_gun": 7, "sebep": "tekrarlayan hakaret"}, headers=admin)
    assert r.status_code == 200 and r.json()["kalici"] is False
    assert aski_redis[kimlik] == 7 * 86400
    assert denetim_kutusu == [("askiya_alma", kimlik, {"sure_gun": 7, "sebep": "tekrarlayan hakaret"})]

    # 1) giriş reddi — sebep ve tarih mesajda
    r = await auth_client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 403 and "askıya" in r.json()["detail"]
    # 2) eldeki access token — her serviste get_current_user bayrağa bakar
    r = await auth_client.get("/auth/admin/ping", headers=auth_header(kimlik, "user"))
    assert r.status_code == 403 and "askıya" in r.json()["detail"]
    # 3) refresh — token silindi ve hesap askıda
    r = await auth_client.post("/auth/refresh", json={"refresh_token": tokenlar["refresh_token"]})
    assert r.status_code == 401

    # geri aç → bayrak gider, giriş olur, denetime düşer
    r = await auth_client.post(f"/auth/admin/kullanicilar/{kimlik}/geri-ac", headers=admin)
    assert r.status_code == 200 and kimlik not in aski_redis
    r = await auth_client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200
    assert denetim_kutusu[-1][0] == "askiyi_kaldirma"
    # ikinci geri-aç: askıda değil → 404
    r = await auth_client.post(f"/auth/admin/kullanicilar/{kimlik}/geri-ac", headers=admin)
    assert r.status_code == 404


async def test_kalici_aski_ve_detay(auth_client, auth_header, sent_mails, aski_redis, denetim_kutusu):
    email = "kalici@ornek.com"
    await verify_and_login(auth_client, sent_mails, email)
    from services.auth.db import get_pool
    kimlik = str(await get_pool().fetchval("SELECT id FROM credentials WHERE email = $1", email))
    admin = auth_header(uuid4(), "admin")

    r = await auth_client.post(f"/auth/admin/kullanicilar/{kimlik}/askiya-al",
                               json={"sure_gun": None, "sebep": "dolandırıcılık"}, headers=admin)
    assert r.status_code == 200 and r.json()["kalici"] is True
    assert aski_redis[kimlik] is None                    # süresiz anahtar

    r = await auth_client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 403 and "kalıcı" in r.json()["detail"]

    # Detay: diğer servisler testte ayakta değil → sayılar None, ekran yine açılır
    r = await auth_client.get(f"/auth/admin/kullanicilar/{kimlik}", headers=admin)
    assert r.status_code == 200
    d = r.json()
    assert d["askida"] and d["kalici"] and d["askiya_sebebi"] == "dolandırıcılık"
    assert d["sayilar"]["yorum"] is None and d["sayilar"]["sikayet_toplam"] is None

    # Arama: e-posta öneki
    r = await auth_client.get("/auth/admin/kullanicilar", params={"q": "kalic"}, headers=admin)
    d = r.json()
    assert [x["id"] for x in d["hesaplar"]] == [kimlik]
    assert d["toplam"] == 1 and d["askida"] == 1
    assert d["sikayetli"] is None                         # servisler testte ayakta değil
    assert d["hesaplar"][0]["yorum"] is None              # "veri yok", 0 değil

    # q'suz: filtreler (en yeni hesaplar)
    await verify_and_login(auth_client, sent_mails, "aktif@ornek.com")
    r = await auth_client.get("/auth/admin/kullanicilar", params={"filtre": "askida"}, headers=admin)
    assert [x["email"] for x in r.json()["hesaplar"]] == [email]
    r = await auth_client.get("/auth/admin/kullanicilar", headers=admin)
    assert len(r.json()["hesaplar"]) == 2
    r = await auth_client.get("/auth/admin/kullanicilar", params={"filtre": "isletme"}, headers=admin)
    assert r.json()["hesaplar"] == []


async def test_admin_admini_askiya_alamaz_ve_yetkisiz_403(auth_client, auth_header, aski_redis,
                                                          denetim_kutusu):
    from services.auth.db import get_pool
    pool = get_pool()
    admin_id = await pool.fetchval(
        "INSERT INTO credentials (email, password_hash, role, email_verified) "
        "VALUES ('yonetici@ornek.com', 'x', 'admin', true) RETURNING id")
    r = await auth_client.post(f"/auth/admin/kullanicilar/{admin_id}/askiya-al",
                               json={"sure_gun": 1, "sebep": "deneme"},
                               headers=auth_header(uuid4(), "admin"))
    assert r.status_code == 404 and aski_redis == {} and denetim_kutusu == []

    r = await auth_client.post(f"/auth/admin/kullanicilar/{admin_id}/askiya-al",
                               json={"sure_gun": 1, "sebep": "deneme"},
                               headers=auth_header(uuid4(), "user"))
    assert r.status_code == 403


async def test_kayitta_ip_ozeti_duz_degil(auth_client):
    r = await auth_client.post("/auth/register",
                               json={"email": "ip@ornek.com", "password": PASSWORD, "role": "user"},
                               headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})
    assert r.status_code in (200, 201)
    from services.auth.db import get_pool
    ozet = await get_pool().fetchval(
        "SELECT kayit_ip_hash FROM credentials WHERE email = 'ip@ornek.com'")
    assert ozet and len(ozet) == 64 and "203.0.113.7" not in ozet


async def test_ic_ozet_uclari_calisir(business_client, menu_client, message_client, user_client,
                                      internal_headers):
    """Her servisin iç admin uçları kendi DB'sinde sorunsuz çalışır (boş hesap → sıfırlar)."""
    k = uuid4()
    for client, yol in [(business_client, "business-api"), (menu_client, "menu-api"),
                        (message_client, "message-api")]:
        r = await client.get(f"/{yol}/internal/admin/kullanici/{k}/ozet", headers=internal_headers)
        assert r.status_code == 200, (yol, r.text)
        assert r.json()["sikayet_toplam"] == 0
        # token'sız iç çağrı reddedilir
        assert (await client.get(f"/{yol}/internal/admin/kullanici/{k}/ozet")).status_code in (401, 403)

    for client, yol in [(user_client, "user-api"), (business_client, "business-api")]:
        r = await client.get(f"/{yol}/internal/admin/ara", params={"q": "a%_"}, headers=internal_headers)
        assert r.status_code == 200 and r.json() == []
    r = await business_client.get("/business-api/internal/admin/adlar", params={"ids": str(k)},
                                  headers=internal_headers)
    assert r.status_code == 200 and r.json() == []
    for client, yol in [(business_client, "business-api"), (menu_client, "menu-api"),
                        (message_client, "message-api")]:
        r = await client.get(f"/{yol}/internal/admin/kullanicilar/ozet", params={"ids": str(k)},
                             headers=internal_headers)
        assert r.status_code == 200 and r.json()[str(k)]["sikayet_toplam"] == 0, (yol, r.text)



async def test_icerik_karari_yazarin_gecmisinde(auth_client, auth_header, internal_headers):
    """Yorum/mesaj kararında hedef rapordur; yazarın kimliği ayrıntıda → hesap geçmişinde görünür."""
    import json
    yazar = str(uuid4())
    kayit = {"type": "admin.karar", "kayit_id": str(uuid4()), "admin_id": str(uuid4()),
             "islem": "yorum_sikayeti_kaldirildi", "hedef_tur": "yorum_sikayeti",
             "hedef_id": str(uuid4()), "ayrinti": json.dumps({"karar": "removed", "kullanici_id": yazar})}
    r = await auth_client.post("/auth/internal/denetim", json=kayit, headers=internal_headers)
    assert r.status_code == 204
    r = await auth_client.get("/auth/admin/denetim", params={"hedef_id": yazar},
                              headers=auth_header(uuid4(), "admin"))
    assert [x["islem"] for x in r.json()] == ["yorum_sikayeti_kaldirildi"]
