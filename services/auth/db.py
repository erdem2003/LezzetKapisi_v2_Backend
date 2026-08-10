""" OK
Auth servisi — veritabanı bağlantısı (asyncpg havuzu).

config.py adresi verir; burada Postgres'e tek bir bağlantı HAVUZU (pool) açarız.
Tüm servis bu havuzu paylaşır. Her sorgu havuzdan bir bağlantı ödünç alır, işi
bitince geri verir. Yeni bağlantı açıp kapatmak pahalı olduğu için havuz kullanırız.

Havuz UYGULAMA AÇILIRKEN bir kez açılır (FastAPI lifespan), ilk istekte değil.
Sebep: tembel açılışta iki eşzamanlı istek `_pool is None` görüp İKİ havuz açabilir
(yarış koşulu) — biri kaybolur ama bağlantıları Postgres'te açık kalır.
"""

import asyncpg
from services.auth.config import settings

# _pool = önceden açılmış, hazır bekleyen bir grup veritabanı bağlantısı.
# Bu havuz olmasaydı her istekte bağlantı açıp kapatmak gerekirdi.
_pool: asyncpg.Pool | None = None


async def init_pool() -> asyncpg.Pool:
    """Havuzu açar. Yalnızca uygulama açılışında (lifespan) çağrılır."""
    global _pool
    if _pool is not None:
        return _pool

    _pool = await asyncpg.create_pool(   # bağlanamazsa hata fırlatır
        dsn=settings.auth_db_url,        # postgresql://...  (asyncpg EKİ OLMADAN)
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
        command_timeout=60,              # bir sorgu 60 sn'den uzun sürerse iptal
        # PgBouncer (transaction pooling) kullanılırsa buraya statement_cache_size=0
        # eklenmeli — yoksa "prepared statement already exists" hatası alınır.
    )
    return _pool


def get_pool() -> asyncpg.Pool:
    """Açık havuzu döner. `await` gerektirmez — havuz zaten hazır.

    Havuz açılmadan çağrılırsa sessizce yeni havuz açmaz, hata fırlatır:
    bu, lifespan'in bağlanmadığını gösteren bir kurulum hatasıdır.
    """
    if _pool is None:
        raise RuntimeError(
            "Veritabanı havuzu açık değil. Uygulama lifespan'inde init_pool() çağrılmalı."
        )
    return _pool


async def ping() -> bool:
    """Postgres gerçekten cevap veriyor mu? /ready (readiness probe) için."""
    try:
        return await get_pool().fetchval("SELECT 1") == 1
        print("Veritabanına ping atabiliyoruz.")
    except Exception:
        return False


async def close_pool() -> None:
    """Uygulama kapanırken havuzu düzgünce kapatır (açık bağlantıları bırakır)."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
