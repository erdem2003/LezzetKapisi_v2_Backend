""" OK
Auth servisinin ayarları.

Ortak JWT ayarları shared/config.py'da. Buraya sadece Auth'a özel değerleri
(kendi veritabanı, SMTP bilgileri) ekliyoruz — aynı basit mantıkla: os.getenv.
"""

import os
from shared.config import BaseConfig

class AuthConfig(BaseConfig):
    # Auth'a özel: kendi veritabanı (her servisin kendi DB'si var)
    auth_db_url = os.getenv("AUTH_DB_URL")
    # Bağlantı havuzu boyutu (db.py). Yoksa varsayılan: 1..10 arası bağlantı.
    db_pool_min = int(os.getenv("DB_POOL_MIN", "1"))
    db_pool_max = int(os.getenv("DB_POOL_MAX", "10"))


    # Auth'a özel: e-posta doğrulama için SMTP
    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")


# Servis içinde: from services.auth.config import settings
settings = AuthConfig()
