"""
Çekiliş Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)    -> cekilis:zamanlayici ZSET'ini okumak için
  - BUSINESS_SERVICE_URL                 -> internal /cek ucu
  - CEKILIS_POLL_INTERVAL_S              -> tur aralığı (saniye)

Diğer worker'lardan (rating/push/mail) farkı: bir Redis Stream değil, zaman
tabanlı bir ZSET yokluyor (cekilis.md §6.3) — poll_interval_s bu yüzden burada var,
diğerlerinde yok (onlar XREADGROUP'un block_ms'i ile beklerler, uyku döngüsü değil).
"""

import os

from shared.config import BaseConfig


class CekilisWorkerConfig(BaseConfig):
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    # Faz 12 — grup kararı zamanlayıcısı message servisinin iç ucunu çağırır.
    message_service_url = os.getenv("MESSAGE_SERVICE_URL", "http://localhost:8007")
    # 30 sn: katılım penceresi tipik olarak saatler sürüyor (cekilis.md §6.2), bu
    # yüzden 30 sn'lik bir gecikme kazananın deneyimini etkilemez; daha sık taramak
    # yalnızca gereksiz Redis/HTTP trafiği demek olurdu.
    poll_interval_s = int(os.getenv("CEKILIS_POLL_INTERVAL_S", "30"))


settings = CekilisWorkerConfig()
