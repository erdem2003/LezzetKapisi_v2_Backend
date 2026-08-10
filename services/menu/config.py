"""
Menu servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (BaseConfig) — Dilim 1'de get_current_user /
require_role için kullanılacak. Buraya sadece Menu'ya özel değeri (kendi veritabanı)
ekliyoruz — auth/business ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class MenuConfig(BaseConfig):
    # Menu'ya özel: kendi veritabanı (database-per-service)
    menu_db_url = os.getenv("MENU_DB_URL")
    # Şehir aggregator'ı: curated menü rafı şehre göre süzülürken business'a "bu ildeki id'ler"
    # diye sorar (menü ile business AYRI DB → menünün şehri işletmeden gelir).
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    # Bağlantı havuzu boyutu (db.py). Yoksa varsayılan: 1..10 arası bağlantı.
    db_pool_min = int(os.getenv("DB_POOL_MIN", "1"))
    db_pool_max = int(os.getenv("DB_POOL_MAX", "10"))


# Servis içinde: from services.menu.config import settings
settings = MenuConfig()
