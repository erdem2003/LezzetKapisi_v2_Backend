"""
Push Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:push'u tüketmek için
  - AUTH_SERVICE_URL                   → subject_id → cihaz jetonları
  - FCM_CREDENTIALS_FILE               → Firebase servis hesabı JSON'u (SIR)
  - FCM_PROJECT_ID                     → Firebase proje kimliği
"""

import os

from shared.config import BaseConfig


class PushWorkerConfig(BaseConfig):
    auth_service_url = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")

    # FCM kimlik bilgileri. YOKSA worker "kuru mod"da çalışır: bildirimi gönderir gibi
    # yapıp loglar. Böylece akışın tamamı (event → worker → jeton çözümü → gönderim)
    # kimlik bilgisi olmadan da uçtan uca denenebilir.
    fcm_credentials_file = os.getenv("FCM_CREDENTIALS_FILE")
    fcm_project_id = os.getenv("FCM_PROJECT_ID")


settings = PushWorkerConfig()
