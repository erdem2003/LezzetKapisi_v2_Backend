"""
Auth servisi — veritabanı bağlantısı (auth_db).

Havuz mantığının tamamı `shared/db.py`'de (dört servis ortak). Burada yalnızca
"hangi veritabanı" sorusu cevaplanır.
"""

from shared.db import Database
from services.auth.config import settings

_db = Database(settings.auth_db_url, settings, name="auth")

# Modül seviyesinde açılır: `from services.auth.db import get_pool` çalışmaya devam etsin.
init_pool, get_pool, ping, close_pool = _db.baglantilar()
