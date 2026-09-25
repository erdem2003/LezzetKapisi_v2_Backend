"""
Audit Worker ayarları.

  - REDIS_QUEUE_URL (BaseConfig'ten) → stream:audit'i tüketmek için
  - AUTH_SERVICE_URL                  → kaydı auth'un iç ucuna yazdırmak için
"""

import os

from shared.config import BaseConfig


class AuditWorkerConfig(BaseConfig):
    auth_service_url = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")


settings = AuditWorkerConfig()
