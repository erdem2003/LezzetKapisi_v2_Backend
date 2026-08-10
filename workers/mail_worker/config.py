"""
Mail Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:mail'i tüketmek için
  - AUTH_SERVICE_URL                   → sub_id → email çözmek için
  - SMTP_*                             → e-posta gönderimi
"""

import os

from shared.config import BaseConfig


class MailWorkerConfig(BaseConfig):
    auth_service_url = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")

    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")


settings = MailWorkerConfig()
