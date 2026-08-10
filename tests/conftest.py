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

os.environ["JWT_SECRET"] = "test-jwt-secret-sadece-testler-icin"
os.environ["INTERNAL_TOKEN"] = "test-internal-token"

# Redis: testlerde kuyruk/cache best-effort. Erişilemezse kod zaten sessizce
# devam ediyor (event_bus/cache "birincil işi engelleme" felsefesi) — testler
# bu davranışa da dolaylı olarak bakmış olur.
os.environ.setdefault("REDIS_QUEUE_URL", "redis://localhost:6380/1")
os.environ.setdefault("REDIS_CACHE_URL", "redis://localhost:6379/1")

# SMTP: sahte değerler; gerçek gönderim monkeypatch ile engelleniyor (aşağıda).
os.environ.setdefault("SMTP_HOST", "localhost")
os.environ.setdefault("SMTP_PORT", "1025")
os.environ.setdefault("SMTP_USER", "test@lezzetkapisi.local")
os.environ.setdefault("SMTP_PASSWORD", "test")

# --- 2) Artık proje modülleri güvenle import edilebilir --------------------
import asyncio  # noqa: E402

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from tests import _migrations  # noqa: E402

ADMIN_DSN = f"{PG}/postgres"

# Servis → (test veritabanı adı, her testten önce boşaltılacak tablolar)
#
# Referans/seed tabloları (cities, districts, food_categories) ve PostGIS'in
# spatial_ref_sys'i BİLEREK listede yok: migration'lar tarafından dolduruluyorlar
# ve her testte silinirlerse geo/kategori uçları çalışmaz.
SERVICES = {
    "auth": (
        "auth_test_db",
        ["credentials", "email_verifications", "refresh_tokens"],
    ),
    "user": (
        "user_test_db",
        ["users"],
    ),
    "business": (
        "business_test_db",
        ["business_comments", "business_stars", "business_stats", "businesses"],
    ),
    "menu": (
        "menu_test_db",
        ["menu_comments", "menu_stars", "price_performance", "menu_stats", "menu_items"],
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
    from services.business import db
    from services.business.config import settings
    from services.business.main import app

    await db.init_pool()
    await _truncate(db.get_pool(), settings.business_db_url, SERVICES["business"][1])
    client = await _client(app)
    try:
        yield client
    finally:
        await client.aclose()
        await db.close_pool()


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
