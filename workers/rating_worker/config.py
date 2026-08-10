"""
Rating Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:star / stream:price tüketmek için
  - MENU_SERVICE_URL                   → menü recompute internal ucu
  - BUSINESS_SERVICE_URL               → işletme recompute internal ucu (business stats-split sonrası)
"""

import os

from shared.config import BaseConfig


class RatingWorkerConfig(BaseConfig):
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")


settings = RatingWorkerConfig()
