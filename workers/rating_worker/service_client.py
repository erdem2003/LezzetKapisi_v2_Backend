"""
source'a göre DOĞRU servisin internal 'recompute-stats' ucunu çağırır.

Worker paylaşımlıdır (menü + işletme yıldızları aynı stream'e düşer); hangi servise
yazdıracağını event'teki 'source' söyler. Worker DB'ye DOKUNMAZ — sahibine HTTP atar
(Mail Worker'ın Auth'a sorması gibi; database-per-service).

  ağ / 5xx → exception (worker ACK'lemez → pending kalır → retry)
  UnknownSource → iş KALICI atlanır (ACK)
"""

import requests

from shared.event_bus import SOURCE_BUSINESS, SOURCE_MENU
from shared.internal_token import internal_headers

from workers.rating_worker.config import settings

HTTP_TIMEOUT = 5  # saniye


class UnknownSource(Exception):
    """Bilinmeyen/henüz desteklenmeyen source → iş tekrar denenmez, atlanır."""


def recompute(source: str, target_id: str) -> None:
    """İlgili servisin menu_stats/business_stats'ını yeniden hesaplatır."""
    if source == SOURCE_MENU:
        url = f"{settings.menu_service_url}/menu-api/internal/menu/{target_id}/recompute-stats"
    elif source == SOURCE_BUSINESS:
        url = f"{settings.business_service_url}/business-api/internal/businesses/{target_id}/recompute-stats"
    else:
        raise UnknownSource(f"bilinmeyen source: {source}")

    resp = requests.post(url, headers=internal_headers(), timeout=HTTP_TIMEOUT)
    resp.raise_for_status()   # 4xx/5xx → exception → retry
