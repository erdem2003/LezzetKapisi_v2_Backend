"""
Ortak veritabanı bağlantısı — asyncpg havuzu (dört servisin paylaştığı tuğla).

NEDEN BURADA (D1):
  auth · business · menu · user servislerinin `db.py`'leri birebir aynıydı; gerçek
  fark yalnızca DSN'i hangi ayardan aldıklarıydı. Havuz boyutu, timeout, PgBouncer
  uyumu gibi ayarları dört ayrı dosyada değiştirmek zorunda kalmak, er ya da geç
  yalnızca TEK serviste ortaya çıkan bir hataya dönüşür.

HAVUZ (pool) NEDİR:
  Önceden açılmış, hazır bekleyen bir grup veritabanı bağlantısı. Her sorgu havuzdan
  bir bağlantı ödünç alır, işi bitince geri verir. Bağlantı açıp kapatmak pahalı
  olduğu için tek tek açmak yerine havuz kullanılır.

HAVUZ NE ZAMAN AÇILIR:
  Uygulama AÇILIRKEN bir kez (FastAPI lifespan), ilk istekte DEĞİL. Tembel açılışta
  iki eşzamanlı istek `_pool is None` görüp İKİ havuz açabilir (yarış koşulu); biri
  kaybolur ama açtığı bağlantılar Postgres'te asılı kalır.

KULLANIM — her servisin kendi db.py'sinde:
    from shared.db import Database
    from services.auth.config import settings

    _db = Database(settings.auth_db_url, settings, name="auth")
    init_pool, get_pool, ping, close_pool = _db.baglantilar()
"""

import os

import asyncpg

COMMAND_TIMEOUT = 60   # bir sorgu bu kadar saniyeden uzun sürerse iptal edilir


class Database:
    """Tek bir servisin veritabanı havuzu.

    Her servis KENDİ örneğini kurar (database-per-service): örnekler birbirinden
    bağımsızdır, ortak global durum yoktur.
    """

    def __init__(self, dsn: str, settings, name: str = "") -> None:
        self._dsn = dsn
        self._settings = settings
        self._name = name or "db"
        self._pool: asyncpg.Pool | None = None

    async def init_pool(self) -> asyncpg.Pool:
        """Havuzu açar. Yalnızca uygulama açılışında (lifespan) çağrılır."""
        if self._pool is not None:
            return self._pool

        # DB_SCHEMA: ucretsiz bulut planlarinda tek Postgres orneginde birden fazla
        # veritabani acilamaz. O durumda her servis KENDI SEMASINDA calisir ve
        # izolasyon veritabani yerine sema + rol duzeyinde surer. Env verilmezse
        # (compose, K8s, test) davranis degismez: database-per-service aynen gecerli.
        # public search_path'te KALIR — PostGIS fonksiyonlari orada durur.
        sema = os.getenv("DB_SCHEMA")
        server_settings = {"search_path": f"{sema},public"} if sema else None

        self._pool = await asyncpg.create_pool(   # bağlanamazsa hata fırlatır
            dsn=self._dsn,                        # postgresql://...  (asyncpg EKİ OLMADAN)
            min_size=self._settings.db_pool_min,
            max_size=self._settings.db_pool_max,
            command_timeout=COMMAND_TIMEOUT,
            server_settings=server_settings,
            # PgBouncer (transaction pooling) kullanılırsa buraya statement_cache_size=0
            # eklenmeli — yoksa "prepared statement already exists" hatası alınır.
        )
        return self._pool

    def get_pool(self) -> asyncpg.Pool:
        """Açık havuzu döner. `await` gerektirmez — havuz zaten hazır.

        Havuz açılmadan çağrılırsa sessizce yeni havuz AÇMAZ, hata fırlatır: bu,
        lifespan'in bağlanmadığını gösteren bir kurulum hatasıdır ve gizlenmemeli.
        """
        if self._pool is None:
            raise RuntimeError(
                f"[{self._name}] Veritabanı havuzu açık değil. "
                "Uygulama lifespan'inde init_pool() çağrılmalı."
            )
        return self._pool

    async def ping(self) -> bool:
        """Postgres gerçekten cevap veriyor mu? /ready (readiness probe) için."""
        try:
            return await self.get_pool().fetchval("SELECT 1") == 1
        except Exception:
            return False

    async def close_pool(self) -> None:
        """Uygulama kapanırken havuzu düzgünce kapatır (açık bağlantıları bırakır)."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def baglantilar(self):
        """Servisin db.py'sinin dışarı vereceği dört fonksiyon.

        Neden böyle: mevcut kodun tamamı `from services.auth.db import get_pool` ve
        `db.init_pool()` biçiminde MODÜL SEVİYESİNDE isim bekliyor (55 çağrı yeri).
        Bağlı metotları modül seviyesine taşıyarak tek bir çağrı yerini bile
        değiştirmeden ortak sınıfa geçiyoruz.
        """
        return self.init_pool, self.get_pool, self.ping, self.close_pool
