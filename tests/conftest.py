"""
Test altyapısı — ortak fixture'lar.

TASARIM KARARLARI:

1) ORTAM DEĞİŞKENLERİ EN ÜSTTE, HER İMPORTTAN ÖNCE.
   Servislerin config.py'leri `os.getenv`'i SINIF TANIMLANIRKEN (yani import anında)
   okuyor. Bu yüzden env'i burada, `services...` import edilmeden önce ayarlıyoruz.
   `shared/config.py`'deki load_dotenv varsayılan olarak override=False → .env
   bizim değerlerimizi EZMEZ.

2) AYRI TEST VERİTABANLARI (`*_test_db`).
   Testler GERÇEK şema üzerinde çalışır (sahte tablo yok) ama geliştirme
   veritabanına DOKUNMAZ. Oturum başında sıfırdan kurulur.

3) GÜVENLİK KİLİDİ.
   TRUNCATE atmadan önce DSN'in "_test_db" ile bittiği doğrulanır. Yanlış
   yapılandırma yüzünden geliştirme verisinin silinmesi bu sayede imkânsız.

4) SMTP SAHTE.
   Testler gerçek e-posta göndermez; `sent_mails` fixture'ı gönderilen kodu yakalar
   (doğrulama akışını test edebilmek için kodu bilmek gerekiyor).
"""

import os

# --- 1) ENV: buradan sonraki HİÇBİR import bundan önce çalışmamalı ---------
PG = "postgresql://lezzet:lezzet@localhost:5433"

os.environ["AUTH_DB_URL"] = f"{PG}/auth_test_db"
os.environ["USER_DB_URL"] = f"{PG}/user_test_db"
os.environ["BUSINESS_DB_URL"] = f"{PG}/business_test_db"
os.environ["MENU_DB_URL"] = f"{PG}/menu_test_db"
os.environ["MESSAGE_DB_URL"] = f"{PG}/message_test_db"

os.environ["JWT_SECRET"] = "test-jwt-secret-sadece-testler-icin"
os.environ["INTERNAL_TOKEN"] = "test-internal-token"

# F4 mimari denetimi: chatbot artık menu_db/business_db'ye DOĞRUDAN bağlanmıyor
# (eski chatbot_ro salt-okunur rolü veritabanından kaldırıldı) — CHATBOT_MENU_DB_URL/
# CHATBOT_BUSINESS_DB_URL burada artık AYARLANMIYOR. chatbot_client fixture'ı
# business_client/menu_client'ın ASGITransport'una yönlendirir (bkz. aşağısı).
os.environ.setdefault("OPENAI_API_KEY", "test-anahtar-kullanilmayacak")

# Redis: testlerde kuyruk/cache best-effort. Erişilemezse kod zaten sessizce
# devam ediyor (event_bus/cache "birincil işi engelleme" felsefesi) — testler
# bu davranışa da dolaylı olarak bakmış olur.
os.environ.setdefault("REDIS_QUEUE_URL", "redis://localhost:6380/1")
os.environ.setdefault("REDIS_CACHE_URL", "redis://localhost:6379/1")
# Chef araç önbelleği testlerde kapalı: her test kendi verisini kurar (services/chatbot/repository/onbellek.py).
os.environ.setdefault("CHATBOT_ARAC_ONBELLEK", "0")

# SMTP: sahte değerler; gerçek gönderim monkeypatch ile engelleniyor (aşağıda).
os.environ.setdefault("SMTP_HOST", "localhost")
os.environ.setdefault("SMTP_PORT", "1025")
os.environ.setdefault("SMTP_USER", "test@lezzetkapisi.local")
os.environ.setdefault("SMTP_PASSWORD", "test")

# --- #46-#49 / #51: kademeli güven ayarları — TESTLERDE SABİTLENİR -----------
# ⚠️ Bunlar buraya 2026-08-24'te, CI KIRMIZI YANDIĞI İÇİN eklendi ve testlerin
# gizli bir bağımlılığını ortaya çıkardılar.
#
# Ne oldu: `test_promosyon_ziyaretinin_yildizi_ortalamayi_etkilemez` yerelde geçip
# CI'da düştü. Sebep `CHECKIN_DWELL_MINUTES`: yereldeki `.env` bunu **0** yapıyordu,
# ama `.env` .gitignore'da olduğu için CI'da yok → `config.py`'nin varsayılanı (**5**)
# devreye girdi. O zaman `create_check_in` satırı `usable_from = now() + 5 dk` ile
# açılıyor, `upsert_star`ın "aktif check-in" penceresi (`now() >= usable_from`) hiçbir
# şey bulamıyor ve `promosyon_ziyareti` damgası basılmıyor.
#
# Yani test, ürün kodunda değil **takip edilmeyen bir dosyada** duran bir değere
# bağlıydı. Ayar farkının davranışı değiştirmesi doğru (bu bir SAHA ayarı, kod sabiti
# değil — config.py notu); yanlış olan testin onu sabitlememesiydi. DB URL'leri,
# JWT_SECRET ve INTERNAL_TOKEN zaten burada sabitleniyordu; bunlar da öyle olmalıydı.
#
# `setdefault` DEĞİL doğrudan atama: `.env` yerelde bu değerleri farklı verirse test
# sonucu makineden makineye değişirdi — testin bütün amacı bunun tersi.
os.environ["CHECKIN_DWELL_MINUTES"] = "0"      # bekleme yok: test anında oy verebilmeli
os.environ["CHECKIN_RADIUS_M"] = "150"
os.environ["CHECKIN_WINDOW_HOURS"] = "24"
os.environ["CHECKIN_MENU_QUOTA"] = "5"
os.environ["CHECKIN_MAX_ACCURACY_M"] = "100"
os.environ["TRUST_MIN_VERIFIED"] = "3"
# Odullu reklam: CANLI varsayilani (kapali). Yerel .env bunu true verir; acik davranisi
# sinayan testler `talep_acik` fixture'iyla (test_odul.py) kendileri acar.
os.environ["ODUL_ISTEMCI_TALEBI"] = "false"
os.environ.setdefault("QR_SIGNING_SECRET", "test-qr-imza-sirri")

# --- 2) Artık proje modülleri güvenle import edilebilir --------------------
import asyncio  # noqa: E402

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from tests import _migrations  # noqa: E402
from uuid import uuid4

ADMIN_DSN = f"{PG}/postgres"

# Servis → (test veritabanı adı, her testten önce boşaltılacak tablolar)
#
# Referans/seed tabloları (cities, districts, food_categories) ve PostGIS'in
# spatial_ref_sys'i BİLEREK listede yok: migration'lar tarafından dolduruluyorlar
# ve her testte silinirlerse geo/kategori uçları çalışmaz.
SERVICES = {
    "auth": (
        "auth_test_db",
        # device_tokens credentials'tan ONCE: FK ona bakiyor
        ["device_tokens", "email_verifications", "refresh_tokens", "credentials",
         "admin_denetim", "admin_uyari_karar"],
    ),
    "user": (
        "user_test_db",
        ["collection_items", "collections", "favorites", "users",
         "chef_mesaj", "chef_sohbet", "chef_defter", "chef_hafiza", "butce_modu"],
    ),
    "business": (
        "business_test_db",
        # check_ins businesses'tan ONCE: business_comments.check_in_id ona bakiyor
        # cekilis_* tabloları da AYNI nedenle cekilisler'den ÖNCE (child FK'ler)
        # ve cekilisler businesses'tan ÖNCE (business_id FK'si var).
        ["rezervasyonlar", "rezervasyon_ayar",
         "calisanlar", "doluluk_anlik", "salon_masalar", "salon_alanlari", "doluluk_olaylari",
         "doluluk_abonelik", "doluluk_saatlik",
         "business_comment_votes", "business_comment_reports", "business_answers",
         "business_questions", "business_view_stats", "business_verifications",
         "campaigns", "business_comments", "business_stars", "check_ins",
         "cekilis_kuponlar", "cekilis_katilimlar", "cekilis_gizli", "cekilisler",
         "business_stats", "businesses"],
    ),
    "menu": (
        "menu_test_db",
        ["menu_comment_votes", "menu_comment_reports", "price_history", "oneri_geri_bildirim",
         "menu_comments", "menu_stars", "price_performance", "menu_stats", "menu_items"],
    ),
    "message": (
        "message_test_db",
        # message_reports ve conversation_reads ONCE: FK'leri messages/conversations'a bakiyor
        # Faz 12: karar tabloları en önde (karar_oylar → karar_adaylar → kararlar FK zinciri)
        ["karar_oylar", "karar_adaylar", "karar_uyeler", "kararlar",
         "message_reports", "conversation_reads", "messages", "conversations",
         "business_blocks", "ignored_requesters", "friendships", "friend_requests"],
    ),
}


# ---------------------------------------------------------------------------
# Oturum kurulumu: test veritabanlarını sıfırdan kur
# ---------------------------------------------------------------------------
async def _rebuild_databases() -> None:
    admin = await asyncpg.connect(ADMIN_DSN)
    try:
        for service, (dbname, _) in SERVICES.items():
            # FORCE: açık bağlantı varsa da düşür (PG13+). Önceki çökmüş bir
            # oturumdan kalan bağlantı kurulumu bloklamasın.
            await admin.execute(f'DROP DATABASE IF EXISTS {dbname} WITH (FORCE)')
            await admin.execute(f"CREATE DATABASE {dbname}")
    finally:
        await admin.close()

    for service, (dbname, _) in SERVICES.items():
        conn = await asyncpg.connect(f"{PG}/{dbname}")
        try:
            await _migrations.apply(conn, service)
        finally:
            await conn.close()


@pytest.fixture(scope="session", autouse=True)
def setup_databases():
    """Oturum başında test veritabanlarını sil-yeniden kur + migration uygula.

    Senkron fixture + asyncio.run: session kapsamlı ASYNC fixture'lar event loop
    kapsamı sorunları çıkarıyor; bu yol daha basit ve öngörülebilir.
    """
    asyncio.run(_rebuild_databases())
    yield


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _assert_test_db(dsn: str) -> None:
    """GÜVENLİK KİLİDİ: yalnızca '_test_db' ile biten veritabanına yazılabilir."""
    dbname = dsn.rsplit("/", 1)[-1]
    if not dbname.endswith("_test_db"):
        raise RuntimeError(
            f"GÜVENLİK: test olmayan veritabanına dokunulmak üzereydi: {dbname}. "
            "conftest'teki env ayarları yanlış."
        )


async def _truncate(pool, dsn: str, tables: list[str]) -> None:
    _assert_test_db(dsn)
    if tables:
        await pool.execute(
            f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"
        )


async def _client(app) -> httpx.AsyncClient:
    """FastAPI app'ine AĞ OLMADAN istek atan istemci (ASGITransport)."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


# ---------------------------------------------------------------------------
# Servis istemcileri — her test TEMİZ veritabanıyla başlar
# ---------------------------------------------------------------------------
@pytest_asyncio.fixture
async def auth_client():
    from services.auth import db
    from services.auth.config import settings
    from services.auth.main import app

    await db.init_pool()
    await _truncate(db.get_pool(), settings.auth_db_url, SERVICES["auth"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pool()


@pytest_asyncio.fixture
async def user_client():
    from services.user import db
    from services.user.config import settings
    from services.user.main import app

    await db.init_pool()
    await _truncate(db.get_pool(), settings.user_db_url, SERVICES["user"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pool()


@pytest_asyncio.fixture
async def business_client():
    from shared import event_bus

    from services.business import db
    from services.business.config import settings
    from services.business.main import app

    await db.init_pool()
    # #51 — cekilis.py'nin ZADD'i (cekilis:zamanlayici) `event_bus.publish`'İ DEĞİL
    # `get_queue()`'yu DOĞRUDAN çağırıyor, yani `sent_mails` yamasının kapsamı dışında
    # kalıyor. ASGITransport uygulamanın lifespan'ini (init_queue) ÇALIŞTIRMAZ — db
    # havuzunun burada elle açılmasıyla AYNI nedenle kuyruk istemcisi de elle açılır.
    await event_bus.init_queue(settings.redis_queue_url)
    await _truncate(db.get_pool(), settings.business_db_url, SERVICES["business"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await event_bus.close_queue()
        await db.close_pool()


@pytest_asyncio.fixture
async def menu_client():
    from services.menu import db
    from services.menu.config import settings
    from services.menu.main import app

    await db.init_pool()
    await _truncate(db.get_pool(), settings.menu_db_url, SERVICES["menu"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pool()


@pytest_asyncio.fixture
async def message_client():
    """Message servisi (arkadaslik + sohbet). Diger client'larla ayni desen."""
    from services.message import db
    from services.message.config import settings
    from services.message.main import app

    await db.init_pool()
    await _truncate(db.get_pool(), settings.message_db_url, SERVICES["message"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pool()


@pytest_asyncio.fixture
async def chatbot_client(business_client, menu_client, monkeypatch):
    """Chatbot servisi.

    F4'TEN SONRA: chatbot'un menu_db/business_db'ye hiçbir bağlantısı yok (eski
    chatbot_ro rolü veritabanından da kaldırıldı) — repository katmanı business/menu
    servislerinin internal uçlarını YALNIZCA HTTP ile çağırıyor. Testte GERÇEK AĞ yok:
    `business_client`/`menu_client` zaten ASGITransport ile o servislerin FastAPI
    uygulamalarına bağlı istemciler — chatbot'un paylaşılan HTTP istemcilerini
    (`db.business_http`/`db.menu_http`) doğrudan BUNLARA yönlendiriyoruz.
    `db.init_pools()` artık yalnızca bu HTTP istemcilerini açıyor (DB havuzu yok).
    """
    from services.chatbot import db
    from services.chatbot.main import app

    await db.init_pools()
    monkeypatch.setattr(db, "business_http", lambda: business_client)
    monkeypatch.setattr(db, "menu_http", lambda: menu_client)
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pools()


@pytest_asyncio.fixture
async def chatbot_veri(chatbot_client):
    """Chatbot tool'larının okuyacağı örnek veriyi yazar.

    Tool'lar iki DB'yi birleştirdiği için veri de İKİ tarafa yazılır:
    işletme business_test_db'ye, menüsü menu_test_db'ye. `business_id` iki
    tarafta da aynı — cross-db FK yok, bağ uygulama seviyesinde.

    F4'TEN SONRA: chatbot'un kendi DB havuzu yok, o yüzden yazma BUSINESS/MENU
    servislerinin KENDİ havuzlarıyla yapılır (`chatbot_client` zaten `business_client`/
    `menu_client`'a bağımlı olduğu için bu havuzlar bu noktada açık) — chatbot yine
    veriyi kendi yazmıyor, yalnızca test kurulumu gerçek DB'ye gerçek servis
    havuzuyla yazıyor.
    """
    from uuid import UUID

    from services.business import db as business_db
    from services.menu import db as menu_db

    isletmeler = [
        # (id, ad, plaka, ilce, lat, lng, yildiz, yorum, labels)
        ("aaaaaaaa-0000-0000-0000-000000000001", "Aspava", "06", "Çankaya",
         39.9200, 32.8500, 4.5, 10, [3, 0, 0, 2, 0, 1, 8, 0]),
        ("aaaaaaaa-0000-0000-0000-000000000002", "Köfteci Yusuf", "06", "Keçiören",
         39.9800, 32.8600, 3.8, 4, [0, 1, 2, 0, 0, 0, 3, 1]),
        ("aaaaaaaa-0000-0000-0000-000000000003", "Uzak Lokanta", "34", "Kadıköy",
         40.9900, 29.0300, 4.9, 2, [0, 0, 0, 0, 0, 0, 2, 0]),
    ]
    bp = business_db.get_pool()
    for bid, ad, plaka, ilce, lat, lng, yildiz, yorum, labels in isletmeler:
        await bp.execute(
            """
            INSERT INTO businesses (business_id, business_name, business_name_lower,
                                    city, district, address, latitude, longitude, location)
            VALUES ($1, $2, lower($2), $3, $4, 'Test cad.', $5, $6,
                    ST_MakePoint($7, $5)::geography)
            """,
            UUID(bid), ad, plaka, ilce, lat, lng, lng,
        )
        await bp.execute(
            """
            INSERT INTO business_stats (business_id, average_star, count_star,
                                        count_comments, labels)
            VALUES ($1, $2, 5, $3, $4)
            """,
            UUID(bid), yildiz, yorum, labels,
        )

    yemekler = [
        # (menu_id, business_id, ad, fiyat, kategori, yildiz, fp, yorum)
        ("bbbbbbbb-0000-0000-0000-000000000001", isletmeler[0][0], "Adana Kebap",
         180.0, [1], 4.6, 8.5, 12),
        ("bbbbbbbb-0000-0000-0000-000000000002", isletmeler[0][0], "Mercimek Çorbası",
         60.0, [2], 4.0, 9.2, 3),
        ("bbbbbbbb-0000-0000-0000-000000000003", isletmeler[1][0], "Köfte Ekmek",
         120.0, [1], 4.2, 7.0, 6),
    ]
    mp = menu_db.get_pool()
    for mid, bid, ad, fiyat, kat, yildiz, fp, yorum in yemekler:
        await mp.execute(
            """
            INSERT INTO menu_items (menu_id, business_id, food_name, food_description,
                                    food_price, category_ids, active)
            VALUES ($1, $2, $3, 'test', $4, $5, true)
            """,
            UUID(mid), UUID(bid), ad, fiyat, kat,
        )
        await mp.execute(
            """
            INSERT INTO menu_stats (menu_id, average_star, count_star,
                                    average_price_performance, count_price_performance,
                                    count_command)
            VALUES ($1, $2, 5, $3, 5, $4)
            """,
            UUID(mid), yildiz, fp, yorum,
        )

    return {"isletmeler": isletmeler, "yemekler": yemekler}


# ---------------------------------------------------------------------------
# Kuyruk sahtesi — mail işleri yakalanır (C2)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def sent_mails(monkeypatch):
    """Kuyruğa bırakılan doğrulama maillerini toplar: [(email, kod), ...].

    C2'DEN SONRA: Auth artık SMTP'ye dokunmuyor, `stream:mail`'e iş bırakıyor.
    Bu yüzden yama `event_bus.publish` üzerinde — testler kodu MAİLDEN değil
    EVENT'TEN okur. Testlerin İDDİALARI değişmedi, yalnızca kodu nereden
    aldıkları değişti.

    autouse: hiçbir test gerçek Redis'e/SMTP'ye bağlanamaz.
    Yama router modülüne uygulanır (`from shared import event_bus` ile modül
    nesnesi alındığı için setattr modül üzerinde yapılır).
    """
    from shared import event_bus as eb

    box: list[tuple[str, str]] = []

    async def fake_publish(stream: str, fields: dict, **kwargs) -> str:
        if fields.get("type") == eb.EVENT_MAIL_VERIFICATION:
            box.append((fields["email"], fields["code"]))
        return "0-0"

    monkeypatch.setattr(eb, "publish", fake_publish)
    return box


@pytest.fixture(autouse=True)
def drand_agsiz(monkeypatch):
    """#51 — drand ağ çağrılarını keser: HİÇBİR TEST GERÇEK İNTERNETE ÇIKMAZ.

    `test_cekilis_drand.py` bunu zaten kendi içinde yapıyordu ve dosya başlığında
    "CI'de dış servise bağımlılık YASAK" yazıyordu — ama kural yalnızca o dosyada
    uygulanmıştı. Çekiliş açan DİĞER bütün testler (`test_cekilis_katilim`,
    `_dogrulama`, `_iptal`, `_katildiklarim`, `_odul_kazanan`) gerçekten
    `api.drand.sh`'a çıkıyordu. CI loglarında görünen kanıt:
    `GET https://api.drand.sh/public/6403148 "HTTP/1.1 425 Too Early"` — çağrı
    gerçekten ağa gitmiş.

    İki bedeli vardı: her çekiliş açılışına ~2.5 sn ağ turu bindiriyordu ve CI'yi
    dış bir servisin erişilebilirliğine bağlıyordu.

    Varsayılan `None`: drand erişilemez sayılır, kod `drand_kullanildi=False` ile
    **tohum-tek moduna** düşer — zaten kodun tasarlanmış davranışı (best-effort,
    cekilis.md §5.3). drand davranışını SINAYAN testler bu fixture'dan SONRA kendi
    yamalarını uyguladığı için onları etkilemez.
    """
    from shared import drand

    async def _round_yok(target_unix: float):
        return None

    async def _rastgelelik_yok(round_no: int):
        return None

    monkeypatch.setattr(drand, "round_for_time", _round_yok)
    monkeypatch.setattr(drand, "fetch_randomness", _rastgelelik_yok)


@pytest.fixture(autouse=True)
def kullanici_adi_agsiz(monkeypatch):
    """Faz 8 — message servisi push başlığı için user servisine sorar; testte user
    servisi yok. Ağa çıkmak yerine deterministik bir ad döner ("ad-<ilk 8 hane>")."""
    from services.message import user_client

    async def _sahte(user_id):
        return f"ad-{str(user_id)[:8]}"

    monkeypatch.setattr(user_client, "kullanici_adi", _sahte)


@pytest.fixture
def kuyruk_bozuk(monkeypatch):
    """Kuyruğa yazma hatasını simüle eder (C2'nin 503 davranışını sınamak için)."""
    from shared import event_bus as eb

    async def patlayan_publish(*args, **kwargs):
        raise ConnectionError("kuyruk Redis erişilemez")

    monkeypatch.setattr(eb, "publish", patlayan_publish)


# ---------------------------------------------------------------------------
# Internal token başlığı (C1) — internal uçları çağıran testler kullanır
# ---------------------------------------------------------------------------
@pytest.fixture
def internal_headers() -> dict[str, str]:
    return {"X-Internal-Token": os.environ["INTERNAL_TOKEN"]}


# ---------------------------------------------------------------------------
# JWT üretici — domain servislerini test ederken Auth'a gitmeye gerek yok
# ---------------------------------------------------------------------------
@pytest.fixture
def auth_header():
    """Verilen kimlik/rol için `Authorization: Bearer ...` başlığı üretir.

    Token'ı doğrudan imzalıyoruz çünkü Business/Menu testleri Auth SERVİSİNİ değil,
    kendi yetki mantığını sınıyor. Ayrıca database-per-service: business_test_db'nin
    auth_test_db'den haberi yok — token'daki `sub` tek bağ.
    """
    from shared.config import BaseConfig
    from shared.jwt_utils import create_access_token

    def _header(user_id, role: str = "user") -> dict[str, str]:
        token = create_access_token(str(user_id), role, BaseConfig)
        return {"Authorization": f"Bearer {token}"}

    return _header


# ---------------------------------------------------------------------------
# #13 — Cihaz jetonu testleri icin GERCEK credentials satiri
#
# device_tokens.subject_id -> credentials(id) FK'si var; uydurma bir UUID ile
# ekleme yapilamaz. auth_client fixture'i zaten havuzu aciyor, dogrudan yaziyoruz
# (kayit ucundan gecmek dogrulama kodu/mail akisini da surukleyecekti).
# ---------------------------------------------------------------------------
async def _hesap_ac(email: str):
    from services.auth import db

    return await db.get_pool().fetchval(
        """INSERT INTO credentials (email, password_hash, role, email_verified)
           VALUES ($1, 'test-hash', 'user', true) RETURNING id""",
        email,
    )


@pytest_asyncio.fixture
async def kayitli_hesap(auth_client):
    return await _hesap_ac(f"push-{uuid4()}@test.local")


@pytest_asyncio.fixture
async def ikinci_hesap(auth_client):
    return await _hesap_ac(f"push2-{uuid4()}@test.local")
