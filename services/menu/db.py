"""
Menu servisi — veritabanı bağlantısı (menu_db).

Havuz mantığının tamamı `shared/db.py`'de (dört servis ortak). Burada yalnızca
"hangi veritabanı" sorusu cevaplanır.
"""

from shared.db import Database
from services.menu.config import settings

_db = Database(settings.menu_db_url, settings, name="menu")

# Modül seviyesinde açılır: `from services.menu.db import get_pool` çalışmaya devam etsin.
init_pool, get_pool, ping, close_pool = _db.baglantilar()
