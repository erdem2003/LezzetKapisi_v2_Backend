"""
Business servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (Dilim 1'de token doğrulaması / get_current_user
için kullanılacak). Buraya sadece Business'a özel değeri (kendi veritabanı) ekliyoruz —
auth ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class BusinessConfig(BaseConfig):
    # Business'a özel: kendi veritabanı (database-per-service)
    business_db_url = os.getenv("BUSINESS_DB_URL")
    # Bağlantı havuzu boyutu (db.py). Yoksa varsayılan: 1..10 arası bağlantı.
    db_pool_min = int(os.getenv("DB_POOL_MIN", "1"))
    db_pool_max = int(os.getenv("DB_POOL_MAX", "10"))


# Servis içinde: from services.business.config import settings
settings = BusinessConfig()
