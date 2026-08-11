"""
User servisi — veritabanı bağlantısı (user_db).

Havuz mantığının tamamı `shared/db.py`'de (dört servis ortak). Burada yalnızca
"hangi veritabanı" sorusu cevaplanır.
"""

from shared.db import Database
from services.user.config import settings

_db = Database(settings.user_db_url, settings, name="user")

# Modül seviyesinde açılır: `from services.user.db import get_pool` çalışmaya devam etsin.
init_pool, get_pool, ping, close_pool = _db.baglantilar()
