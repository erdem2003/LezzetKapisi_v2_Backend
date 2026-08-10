"""
Business servisi — veritabanı bağlantısı (asyncpg havuzu).

Auth servisiyle AYNI desen: config.py adresi verir; burada business_db'ye tek bir
bağlantı HAVUZU (pool) açarız. Tüm servis bu havuzu paylaşır. Her sorgu havuzdan bir
bağlantı ödünç alır, işi bitince geri verir.

Havuz UYGULAMA AÇILIRKEN bir kez açılır (FastAPI lifespan), ilk istekte değil:
tembel açılışta iki eşzamanlı istek `_pool is None` görüp İKİ havuz açabilir (yarış
koşulu) — biri kaybolur ama bağlantıları Postgres'te açık kalır.
"""

import asyncpg
from services.business.config import settings

# _pool = önceden açılmış, hazır bekleyen bir grup veritabanı bağlantısı.
_pool: asyncpg.Pool | None = None


async def init_pool() -> asyncpg.Pool:
    """Havuzu açar. Yalnızca uygulama açılışında (lifespan) çağrılır."""
    global _pool
    if _pool is not None:
        return _pool

    _pool = await asyncpg.create_pool(   # bağlanamazsa hata fırlatır
        dsn=settings.business_db_url,    # postgresql://...  (asyncpg EKİ OLMADAN)
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
        command_timeout=60,              # bir sorgu 60 sn'den uzun sürerse iptal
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
    except Exception:
        return False


async def close_pool() -> None:
    """Uygulama kapanırken havuzu düzgünce kapatır (açık bağlantıları bırakır)."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
