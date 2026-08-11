"""
Auth servisinin ayarları.

Ortak ayarlar (JWT, kuyruk/cache Redis, internal token) shared/config.py'da.
Buraya sadece Auth'a özel değerleri ekliyoruz — aynı basit mantıkla: os.getenv.

NOT (C2): SMTP ayarları BURADA YOK. Auth artık e-posta göndermiyor, yalnızca
stream:mail'e iş bırakıyor; SMTP'ye tek dokunan Mail Worker. Bunun pratik faydası:
Auth pod'una SMTP secret'ı verilmesi gerekmiyor (sır yüzeyi küçülür).
"""

import os
from shared.config import BaseConfig

class AuthConfig(BaseConfig):
    # Auth'a özel: kendi veritabanı (her servisin kendi DB'si var)
    auth_db_url = os.getenv("AUTH_DB_URL")


# Servis içinde: from services.auth.config import settings
settings = AuthConfig()
