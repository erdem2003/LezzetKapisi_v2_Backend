"""
User servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (BaseConfig) — get_current_user / require_role
için (Dilim 1'de kullanılacak). Buraya sadece User'a özel değeri (kendi veritabanı)
ekliyoruz — auth/business/menu ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class UserConfig(BaseConfig):
    # User'a özel: kendi veritabanı (database-per-service)
    user_db_url = os.getenv("USER_DB_URL")


# Servis içinde: from services.user.config import settings
settings = UserConfig()
