"""
NLP Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:comment tüketmek için
  - NLP_SERVICE_URL                    → yorum sınıflandırma (BERT) internal ucu
  - BUSINESS_SERVICE_URL               → işletme yorumu labels yazma internal ucu
  - MENU_SERVICE_URL                   → menü yorumu (sıradaki dilim; henüz yok)
"""

import os

from shared.config import BaseConfig


class NlpWorkerConfig(BaseConfig):
    nlp_service_url = os.getenv("NLP_SERVICE_URL", "http://localhost:8007")
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")


settings = NlpWorkerConfig()
