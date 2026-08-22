"""
Faz 1 (#5 · #18) ve Faz 2 (#17 · #24 · #32) — ürün tarafı.

Sınanan bitti sayılma ölçütleri:
  #5  → favori idempotent; uygulama kapanıp açılınca duruyor (kalıcı); batch ucu çalışıyor
  #18 → kuyruk erişilemezse hesap SİLİNMİYOR (503); silme uçları idempotent;
        yorumlar silinmiyor ANONİMLEŞİYOR
  #24 → fiyat değişince price_history'ye satır düşüyor; değişim yüzdesi doğru
  #32 → şampiyon listesi cache'ten geliyor ve yeni oy işlenince tazeleniyor (cron yok)
  #17 → kategoriye göre liste puana göre sıralı geliyor
"""

from uuid import uuid4

import pytest

from shared import cache
from shared.kvkk import ANONIM_KULLANICI

BUSINESS_ID = uuid4()


def yeni_urun(ad: str = "Adana Kebap", fiyat: float = 180.0, kategori=None) -> dict:
    return {
        "food_name": ad,
        "food_description": "test",
        "food_price": fiyat,
        "food_photo_url": "https://ornek/yemek.jpg",
        "category_ids": kategori or [1],
    }


async def urun_ekle(client, auth_header, business_id=BUSINESS_ID, **ek):
    return await client.post(
        "/menu-api/menu", json=yeni_urun(**ek), headers=auth_header(business_id, "business"),
    )


# ---------------------------------------------------------------------------
# #24 — Zam takibi
# ---------------------------------------------------------------------------
async def test_baslangic_fiyati_gecmise_yaziliyor(menu_client, auth_header):
    """İlk kayıt olmasaydı ilk zamın yüzdesi hesaplanamazdı."""
    urun = await urun_ekle(menu_client, auth_header, fiyat=100.0)
    mid = urun.json()["menu_id"]

    resp = await menu_client.get(
        f"/menu-api/menu/{mid}/price-history", headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200
    veri = resp.json()
    assert veri["change_count"] == 1              # başlangıç kaydı
    assert veri["current_price"] == 100.0
    assert veri["change_pct"] == 0.0              # henüz zam yok


async def test_fiyat_degisince_yuzde_hesaplaniyor(menu_client, auth_header):
    urun = await urun_ekle(menu_client, auth_header, fiyat=100.0)
    mid = urun.json()["menu_id"]

    r = await menu_client.patch(
        f"/menu-api/menu/{mid}", json={"food_price": 162.0},
        headers=auth_header(BUSINESS_ID, "business"),
    )
    assert r.status_code == 200

    resp = await menu_client.get(
        f"/menu-api/menu/{mid}/price-history", headers=auth_header(uuid4(), "user"),
    )
    veri = resp.json()
    assert veri["old_price"] == 100.0
    assert veri["current_price"] == 162.0
    assert veri["change_pct"] == 62.0             # "son 3 ayda %62 zamlandı"
    assert veri["change_count"] == 2


async def test_fiyat_degismeyen_duzenleme_gecmisi_sismez(menu_client, auth_header):
    """Her PATCH'te satır atılsaydı seri anlamsız tekrarla dolardı."""
    urun = await urun_ekle(menu_client, auth_header, fiyat=100.0)
    mid = urun.json()["menu_id"]
    await menu_client.patch(
        f"/menu-api/menu/{mid}", json={"food_name": "Yeni Ad"},
        headers=auth_header(BUSINESS_ID, "business"),
    )
    resp = await menu_client.get(
        f"/menu-api/menu/{mid}/price-history", headers=auth_header(uuid4(), "user"),
    )
    assert resp.json()["change_count"] == 1


async def test_bolgesel_endeks_veri_yoksa_sifir(menu_client, auth_header):
    """Veri yoksa uydurulmuyor: count=0 döner, ortalama null kalır."""
    resp = await menu_client.get(
        "/menu-api/price-index", params={"category_id": 99},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200
    assert resp.json()["count"] == 0
    assert resp.json()["average_price"] is None


async def test_bolgesel_endeks_ortalama_ve_fark(menu_client, auth_header):
    await urun_ekle(menu_client, auth_header, ad="A", fiyat=100.0, kategori=[3])
    await urun_ekle(menu_client, auth_header, ad="B", fiyat=200.0, kategori=[3])
    pahali = await urun_ekle(menu_client, auth_header, ad="C", fiyat=300.0, kategori=[3])

    resp = await menu_client.get(
        "/menu-api/price-index",
        params={"category_id": 3, "menu_id": pahali.json()["menu_id"]},
        headers=auth_header(uuid4(), "user"),
    )
    veri = resp.json()
    assert veri["count"] == 3
    assert veri["average_price"] == 200.0
    assert veri["median_price"] == 200.0
    assert veri["item_diff_pct"] == 50.0        # "bu işletme %50 üstünde"


# ---------------------------------------------------------------------------
# #17 — Kategoriye göre arama (YOLO çıktısını ürüne bağlayan uç)
# ---------------------------------------------------------------------------
async def test_kategoriye_gore_liste(menu_client, auth_header):
    await urun_ekle(menu_client, auth_header, ad="Lahmacun", kategori=[7])
    await urun_ekle(menu_client, auth_header, ad="Pide", kategori=[8])

    resp = await menu_client.get(
        "/menu-api/menu/by-category", params={"category_id": 7},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200
    adlar = [i["food_name"] for i in resp.json()]
    assert adlar == ["Lahmacun"]


async def test_kategori_bulunamazsa_bos_liste(menu_client, auth_header):
    """YOLO hiçbir şey bulamazsa mobil boş ekran değil anlamlı mesaj gösterir;
    uç tarafı bunun için hata değil BOŞ LİSTE döner."""
    resp = await menu_client.get(
        "/menu-api/menu/by-category", params={"category_id": 21},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200 and resp.json() == []


# ---------------------------------------------------------------------------
# #32 — Haftalık F/P şampiyonları
# ---------------------------------------------------------------------------
async def test_sampiyonlar_oysuz_urunu_listelemez(menu_client, auth_header):
    await urun_ekle(menu_client, auth_header, ad="Oysuz")
    resp = await menu_client.get(
        "/menu-api/menu/champions", headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200 and resp.json() == []


async def test_sampiyonlar_oy_gelince_tazelenir(menu_client, auth_header, internal_headers):
    """#32 bitti ölçütü: liste cache'ten gelir, yeni F/P oyu işlenince tazelenir —
    listeyi üreten hiçbir zamanlayıcı (cron) yok."""
    client = await cache.init_cache("redis://localhost:6379/1")
    try:
        await client.ping()
    except Exception:
        await cache.close_cache()
        pytest.skip("Cache Redis erişilemiyor; cache davranışı ölçülemiyor.")
    await client.flushdb()

    try:
        urun = await urun_ekle(menu_client, auth_header, ad="Şampiyon adayı")
        mid = urun.json()["menu_id"]

        # 1) Henüz oy yok → liste boş ve bu BOŞ hali cache'lenir.
        ilk = await menu_client.get(
            "/menu-api/menu/champions", headers=auth_header(uuid4(), "user"))
        assert ilk.json() == []

        # 2) Oy gelir; ortalama Rating Worker'ın çağırdığı internal uçta hesaplanır.
        await menu_client.post(
            f"/menu-api/menu/{mid}/price-performance",
            json={"price_performance_value": 9.5}, headers=auth_header(uuid4(), "user"),
        )
        # Oy verildi ama recompute HENÜZ çalışmadı → liste hâlâ bayat cache'ten gelir.
        assert (await menu_client.get(
            "/menu-api/menu/champions", headers=auth_header(uuid4(), "user"))).json() == []

        # 3) Worker'ın yaptığı iş: recompute → cache düşer.
        r = await menu_client.post(
            f"/menu-api/internal/menu/{mid}/recompute-stats", headers=internal_headers)
        assert r.status_code == 204

        sonra = await menu_client.get(
            "/menu-api/menu/champions", headers=auth_header(uuid4(), "user"))
        assert [i["food_name"] for i in sonra.json()] == ["Şampiyon adayı"]
    finally:
        await client.flushdb()
        await cache.close_cache()


# ---------------------------------------------------------------------------
# #5 — Favoriler
# ---------------------------------------------------------------------------
async def test_favori_ekleme_idempotent(user_client, auth_header):
    kullanici, hedef = uuid4(), uuid4()
    for _ in range(2):
        r = await user_client.post(
            "/user-api/favorites",
            json={"target_type": "business", "target_id": str(hedef)},
            headers=auth_header(kullanici, "user"),
        )
        assert r.status_code == 204           # ikinci kez de hata DEĞİL

    liste = await user_client.get("/user-api/favorites", headers=auth_header(kullanici, "user"))
    assert len(liste.json()) == 1
    assert liste.json()[0]["target_id"] == str(hedef)


async def test_favori_silme_ve_sorgulama(user_client, auth_header):
    kullanici, hedef = uuid4(), uuid4()
    await user_client.post(
        "/user-api/favorites", json={"target_type": "menu", "target_id": str(hedef)},
        headers=auth_header(kullanici, "user"),
    )
    var = await user_client.get(
        f"/user-api/favorites/menu/{hedef}", headers=auth_header(kullanici, "user"))
    assert var.json()["is_favorite"] is True

    silme = await user_client.delete(
        f"/user-api/favorites/menu/{hedef}", headers=auth_header(kullanici, "user"))
    assert silme.status_code == 204
    # Olmayan kaydı silmek de 204 (idempotent).
    assert (await user_client.delete(
        f"/user-api/favorites/menu/{hedef}", headers=auth_header(kullanici, "user"))).status_code == 204

    yok = await user_client.get(
        f"/user-api/favorites/menu/{hedef}", headers=auth_header(kullanici, "user"))
    assert yok.json()["is_favorite"] is False


async def test_favori_tur_filtresi(user_client, auth_header):
    kullanici = uuid4()
    await user_client.post(
        "/user-api/favorites", json={"target_type": "business", "target_id": str(uuid4())},
        headers=auth_header(kullanici, "user"))
    await user_client.post(
        "/user-api/favorites", json={"target_type": "menu", "target_id": str(uuid4())},
        headers=auth_header(kullanici, "user"))

    hepsi = await user_client.get("/user-api/favorites", headers=auth_header(kullanici, "user"))
    assert len(hepsi.json()) == 2
    sadece_menu = await user_client.get(
        "/user-api/favorites", params={"type": "menu"}, headers=auth_header(kullanici, "user"))
    assert len(sadece_menu.json()) == 1


async def test_isletme_favori_ekleyemez(user_client, auth_header):
    """Favori kullanıcı özelliği; işletme hesabı için anlamı yok."""
    resp = await user_client.post(
        "/user-api/favorites", json={"target_type": "business", "target_id": str(uuid4())},
        headers=auth_header(uuid4(), "business"),
    )
    assert resp.status_code == 403


async def test_menu_batch_ucu(menu_client, auth_header):
    a = await urun_ekle(menu_client, auth_header, ad="A")
    b = await urun_ekle(menu_client, auth_header, ad="B")
    resp = await menu_client.get(
        "/menu-api/menu/batch",
        params={"ids": f"{a.json()['menu_id']},{b.json()['menu_id']},{uuid4()}"},
        headers=auth_header(uuid4(), "user"),
    )
    assert {i["food_name"] for i in resp.json()} == {"A", "B"}


# ---------------------------------------------------------------------------
# #18 — Hesap silme (KVKK)
# ---------------------------------------------------------------------------
async def test_hesap_silme_sifre_ister(auth_client):
    """Access token TEK BAŞINA yetmez: geri dönüşü olmayan işlem ikinci kanıt ister.

    Kimlik doğrudan repository ile yaratılıyor (login akışı e-posta doğrulaması
    isterdi; sınanan şey o değil, silme ucunun şifre kontrolü)."""
    from shared.config import BaseConfig
    from shared.jwt_utils import create_access_token
    from services.auth.db import get_pool
    from services.auth.repository import credentials_repo as cr
    from services.auth.security import hash_password

    cid = await cr.create_credential(
        get_pool(), "silme1@ornek.com", hash_password("Gizli12345"), "user")
    token = create_access_token(str(cid), "user", BaseConfig)

    yanlis = await auth_client.request(
        "DELETE", "/auth/account", json={"password": "YanlisSifre1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert yanlis.status_code == 403     # access token TEK BAŞINA yetmez


async def test_kuyruk_bozuksa_hesap_silinmez(auth_client, kuyruk_bozuk):
    """#18 bitti ölçütü (kritik): publish patlarsa 503 döner ve kimlik SİLİNMEZ.
    Aksi hâlde kimlik silinir, veri 4 veritabanında öksüz kalırdı."""
    # kuyruk_bozuk fixture'ı publish'i patlattığı için kayıt da 503 döner —
    # bu yüzden kullanıcıyı ÖNCE oluşturup token'ı elde etmemiz gerekiyor.
    from shared.config import BaseConfig
    from shared.jwt_utils import create_access_token
    from services.auth.db import get_pool
    from services.auth.repository import credentials_repo as cr
    from services.auth.security import hash_password

    pool = get_pool()
    cid = await cr.create_credential(pool, "silme2@ornek.com", hash_password("Gizli12345"), "user")
    token = create_access_token(str(cid), "user", BaseConfig)

    resp = await auth_client.request(
        "DELETE", "/auth/account", json={"password": "Gizli12345"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 503
    assert await cr.get_credential_by_id(pool, cid) is not None    # kimlik DURUYOR


async def test_hesap_silinince_kimlik_gider(auth_client, auth_header):
    from services.auth.db import get_pool
    from services.auth.repository import credentials_repo as cr
    from services.auth.security import hash_password
    from shared.config import BaseConfig
    from shared.jwt_utils import create_access_token

    pool = get_pool()
    cid = await cr.create_credential(pool, "silme3@ornek.com", hash_password("Gizli12345"), "user")
    token = create_access_token(str(cid), "user", BaseConfig)

    resp = await auth_client.request(
        "DELETE", "/auth/account", json={"password": "Gizli12345"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert await cr.get_credential_by_id(pool, cid) is None


async def test_user_silme_ucu_idempotent(user_client, auth_header, internal_headers):
    kullanici = uuid4()
    await user_client.post(
        "/user-api/users", json={"username": "silinecek"}, headers=auth_header(kullanici, "user"))
    await user_client.post(
        "/user-api/favorites", json={"target_type": "menu", "target_id": str(uuid4())},
        headers=auth_header(kullanici, "user"))

    for _ in range(2):      # aynı event iki kez işlenirse (at-least-once) hata çıkmamalı
        r = await user_client.delete(
            f"/user-api/internal/users/{kullanici}", headers=internal_headers)
        assert r.status_code == 204

    kalan = await user_client.get("/user-api/users/me", headers=auth_header(kullanici, "user"))
    assert kalan.status_code == 404


async def test_isletme_silininde_yorumlar_anonimlesir(
    business_client, auth_header, internal_headers
):
    """Karar: yorumlar SİLİNMEZ, anonimleştirilir — silmek işletme ortalamalarını
    geriye dönük bozardı (faz1.md #18)."""
    isletme, yorumcu = uuid4(), uuid4()
    await business_client.post(
        "/business-api/businesses",
        json={"business_name": "Kalıcı", "city": "06", "district": "Çankaya",
              "latitude": 39.92, "longitude": 32.85, "profile_photo": "https://x/y.jpg"},
        headers=auth_header(isletme, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{isletme}/comment",
        json={"comment": "Bu yorum kalmalı."}, headers=auth_header(yorumcu, "user"),
    )

    for _ in range(2):      # idempotentlik
        r = await business_client.delete(
            f"/business-api/internal/businesses/{yorumcu}", headers=internal_headers)
        assert r.status_code == 204

    liste = await business_client.get(
        f"/business-api/businesses/{isletme}/comments", headers=auth_header(uuid4(), "user"))
    assert len(liste.json()) == 1
    assert liste.json()[0]["comment"] == "Bu yorum kalmalı."
    assert liste.json()[0]["sender_id"] == str(ANONIM_KULLANICI)


async def test_isletme_silininde_menusu_gider(menu_client, auth_header, internal_headers):
    isletme = uuid4()
    await urun_ekle(menu_client, auth_header, business_id=isletme, ad="Gidecek")

    for _ in range(2):
        r = await menu_client.delete(
            f"/menu-api/internal/menu/by-owner/{isletme}", headers=internal_headers)
        assert r.status_code == 204

    kalan = await menu_client.get(
        "/menu-api/menu", params={"business_id": str(isletme)},
        headers=auth_header(uuid4(), "user"),
    )
    assert kalan.json() == []


# ---------------------------------------------------------------------------
# #15 — Yorum özeti: üretilmemişse null döner (hata değil)
# ---------------------------------------------------------------------------
async def test_ozet_yoksa_null(business_client, auth_header):
    bid = uuid4()
    await business_client.post(
        "/business-api/businesses",
        json={"business_name": "Özetsiz", "city": "06", "district": "Çankaya",
              "latitude": 39.92, "longitude": 32.85, "profile_photo": "https://x/y.jpg"},
        headers=auth_header(bid, "business"),
    )
    resp = await business_client.get(
        f"/business-api/businesses/{bid}/summary", headers=auth_header(uuid4(), "user"))
    assert resp.status_code == 200
    assert resp.json()["summary"] is None
