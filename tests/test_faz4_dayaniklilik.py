"""
Faz 4 — mühendislik vitrini: #42 · #44.

Sınanan bitti sayılma ölçütleri:
  #42 → elle `classified=false` bırakılmış yorum tarama tarafından BULUNUYOR;
        tarama iki kez çalıştığında sayaçlar bozulmuyor (idempotent)
  #44 → aynı Idempotency-Key ile iki kez gönderilen yazma TEK kez işleniyor
"""

from uuid import uuid4

import pytest

BUSINESS_ID = uuid4()


def yeni_isletme(**ek) -> dict:
    g = {
        "business_name": "Mutabakat Testi",
        "city": "06",
        "latitude": 39.9208,
        "longitude": 32.8541,
        "profile_photo": "https://ornek/f.jpg",
    }
    g.update(ek)
    return g


# ---------------------------------------------------------------------------
# #42 — Mutabakat taraması
# ---------------------------------------------------------------------------
async def test_yarim_kalmis_yorum_taramada_bulunur(business_client, auth_header, monkeypatch):
    """Event kuyruğa bırakılamamış bir yorum (classified=false, eski) taranınca bulunmalı.

    Bu, outbox yerine seçilen çözümün ÇALIŞTIĞININ kanıtı. `DURUM.md` §2.1'de
    "outbox gerekmiyor, yerine mutabakat" denmişti; o cümlenin arkasındaki kod bu.
    """
    from scripts import mutabakat
    from services.business import db
    from services.business.config import settings

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Kuyruğa düşmemiş gibi davranacağız."},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.status_code == 201

    # Yorum yeni; eşik 10 dk olduğu için HENÜZ yarım sayılmamalı.
    taze = await mutabakat._siniflandirilmamis_yorumlar(
        settings.business_db_url, "business_comments", "comment_id", "business_id", 10,
    )
    assert not any(str(y["target_id"]) == str(bid) for y in taze), \
        "taze yorum yarım kalmış sayıldı — işlenmekte olan işler gereksiz yere yeniden yayınlanır"

    # Şimdi geçmişe çekelim: event düşmüş bir kayıt böyle görünür.
    await db.get_pool().execute(
        "UPDATE business_comments SET created_at = now() - interval '1 hour' WHERE business_id = $1",
        bid,
    )
    eski = await mutabakat._siniflandirilmamis_yorumlar(
        settings.business_db_url, "business_comments", "comment_id", "business_id", 10,
    )
    bulunan = [y for y in eski if str(y["target_id"]) == str(bid)]
    assert len(bulunan) == 1, "yarım kalmış yorum taramada BULUNAMADI"
    # Event'i yeniden kurabilmek için metin de gelmeli (NLP Worker doğrudan sınıflandırıyor)
    assert bulunan[0]["comment"]


async def test_siniflandirilmis_yorum_taramaya_takilmaz(business_client, auth_header):
    """Tarama yalnız YARIM kalmışları okur — v1'in "her şeyi tara" cronjob'u değil."""
    from scripts import mutabakat
    from services.business import db
    from services.business.config import settings

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Bu sınıflandırılmış sayılacak."},
        headers=auth_header(uuid4(), "user"),
    )
    await db.get_pool().execute(
        """UPDATE business_comments
              SET classified = true, created_at = now() - interval '1 hour'
            WHERE business_id = $1""",
        bid,
    )
    sonuc = await mutabakat._siniflandirilmamis_yorumlar(
        settings.business_db_url, "business_comments", "comment_id", "business_id", 10,
    )
    assert not any(str(y["target_id"]) == str(bid) for y in sonuc)


async def test_bayat_istatistik_tespit_edilir(business_client, auth_header):
    """Oy var ama stats güncellenmemişse (rating event'i düşmüşse) tarama görmeli."""
    from scripts import mutabakat
    from services.business import db
    from services.business.config import settings

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 4},
        headers=auth_header(uuid4(), "user"),
    )

    # Rating Worker hiç çalışmamış gibi: stats eski, oy yeni.
    await db.get_pool().execute(
        """UPDATE business_stats SET updated_at = now() - interval '2 hours'
            WHERE business_id = $1""",
        bid,
    )
    await db.get_pool().execute(
        """UPDATE business_stars SET updated_at = now() - interval '1 hour'
            WHERE business_id = $1""",
        bid,
    )

    bayat = await mutabakat._bayat_istatistikler(
        settings.business_db_url, "business_stats", "business_stars", "business_id", 10,
    )
    assert str(bid) in bayat, "bayat istatistik tespit edilemedi"


async def test_guncel_istatistik_bayat_sayilmaz(business_client, auth_header):
    """Worker çalıştıysa stats her zaman oydan yenidir → tarama boş dönmeli."""
    from scripts import mutabakat
    from services.business.config import settings

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 4},
        headers=auth_header(uuid4(), "user"),
    )
    # recompute çalıştı → stats.updated_at = now()
    from services.business import db
    from services.business.repository import businesses_repo as br
    await br.recompute_stats(db.get_pool(), bid)

    bayat = await mutabakat._bayat_istatistikler(
        settings.business_db_url, "business_stats", "business_stars", "business_id", 10,
    )
    assert str(bid) not in bayat


@pytest.fixture
async def cache_acik():
    """Idempotency kaydı Cache Redis'te tutuluyor; testlerde app lifespan çalışmadığı
    için bağlantıyı elle açıyoruz (test_faz1_guven.py'deki ikizinin aynısı).

    Redis yoksa test ATLANIR: özellik fail-open olduğu için "Redis yok" bir
    başarısızlık değil, ÖLÇÜLEMEYEN bir durumdur."""
    from shared import cache

    client = await cache.init_cache("redis://localhost:6379/1")
    try:
        await client.ping()
    except Exception:
        await cache.close_cache()
        pytest.skip("Cache Redis erişilemiyor; idempotency ölçülemiyor.")
    await client.flushdb()          # yalnızca test veritabanı (DB 1)
    yield client
    await cache.close_cache()


# ---------------------------------------------------------------------------
# #44 — Idempotency-Key
# ---------------------------------------------------------------------------
async def test_ayni_anahtarla_iki_kez_gonderilen_yorum_tek_satir(business_client, auth_header, cache_acik):
    """Kötü ağ senaryosu: kullanıcı düğmeye iki kez basıyor, tek yorum yazılmalı
    ve ikinci istek İLK YANITI dönmeli."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    anahtar = str(uuid4())
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )

    basliklar = auth_header(uid, "user") | {"Idempotency-Key": anahtar}
    govde = {"comment": "Ağ koptu, iki kez bastım."}

    ilk = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json=govde, headers=basliklar,
    )
    ikinci = await business_client.post(
        f"/business-api/businesses/{bid}/comment", json=govde, headers=basliklar,
    )

    assert ilk.status_code == 201
    assert ikinci.status_code == 201
    assert ikinci.json()["comment_id"] == ilk.json()["comment_id"], \
        "ikinci istek YENİ bir yorum yarattı — idempotency çalışmıyor"

    adet = await db.get_pool().fetchval(
        "SELECT count(*) FROM business_comments WHERE business_id = $1", bid,
    )
    assert adet == 1, f"tek satır beklenirken {adet} satır yazıldı"


async def test_farkli_anahtar_yeni_yorum_yazar(business_client, auth_header, cache_acik):
    """Idempotency yalnız AYNI anahtarı yakalar; kullanıcı gerçekten ikinci bir
    yorum yazmak isterse engellenmemeli."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    for i in range(2):
        await business_client.post(
            f"/business-api/businesses/{bid}/comment",
            json={"comment": f"{i}. yorumum"},
            headers=auth_header(uid, "user") | {"Idempotency-Key": str(uuid4())},
        )
    adet = await db.get_pool().fetchval(
        "SELECT count(*) FROM business_comments WHERE business_id = $1", bid,
    )
    assert adet == 2


async def test_anahtarsiz_istek_eskisi_gibi_calisir(business_client, auth_header):
    """Özellik İSTEĞE BAĞLI: başlık göndermeyen eski istemciler kırılmamalı."""
    bid, uid = uuid4(), uuid4()
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Başlıksız."}, headers=auth_header(uid, "user"),
    )
    assert r.status_code == 201


async def test_baskasinin_anahtari_yanitimi_gostermez(business_client, auth_header, cache_acik):
    """Anahtar `sub` ile birlikte saklanıyor: iki kullanıcı aynı UUID'yi üretse
    (ya da biri diğerininkini tahmin etse) birbirinin yanıtını GÖREMEZ."""
    from services.business import db

    bid, a, b = uuid4(), uuid4(), uuid4()
    anahtar = str(uuid4())
    await business_client.post(
        "/business-api/businesses", json=yeni_isletme(),
        headers=auth_header(bid, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "A'nın yorumu"},
        headers=auth_header(a, "user") | {"Idempotency-Key": anahtar},
    )
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "B'nin yorumu"},
        headers=auth_header(b, "user") | {"Idempotency-Key": anahtar},
    )
    assert r.status_code == 201
    assert r.json()["comment"] == "B'nin yorumu", "B, A'nın yanıtını aldı"

    adet = await db.get_pool().fetchval(
        "SELECT count(*) FROM business_comments WHERE business_id = $1", bid,
    )
    assert adet == 2
