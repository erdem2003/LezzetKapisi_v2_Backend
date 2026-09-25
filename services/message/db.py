"""
Message servisi — veritabanı bağlantısı (message_db).

Havuz mantığının tamamı `shared/db.py`'de (tüm servisler ortak). Burada yalnızca
"hangi veritabanı" sorusu cevaplanır.
"""

from shared.db import Database
from services.message.config import settings

_db = Database(settings.message_db_url, settings, name="message")

# Modül seviyesinde açılır: `from services.message.db import get_pool` çalışsın.
init_pool, get_pool, ping, close_pool = _db.baglantilar()
