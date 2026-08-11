"""
Business servisi — veritabanı bağlantısı (business_db, PostGIS'li).

Havuz mantığının tamamı `shared/db.py`'de (dört servis ortak). Burada yalnızca
"hangi veritabanı" sorusu cevaplanır.
"""

from shared.db import Database
from services.business.config import settings

_db = Database(settings.business_db_url, settings, name="business")

# Modül seviyesinde açılır: `from services.business.db import get_pool` çalışmaya devam etsin.
init_pool, get_pool, ping, close_pool = _db.baglantilar()
