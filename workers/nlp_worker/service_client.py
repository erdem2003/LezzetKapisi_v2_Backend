"""
NLP Worker'ın HTTP istemcisi: yorum metnini NLP servisine sınıflandırtır, sonucu
DOĞRU servisin internal 'classify' ucuna yazdırır.

Worker DB'ye DOKUNMAZ (database-per-service) — sahibine HTTP atar (Rating Worker deseni).
Worker paylaşımlıdır: menü + işletme yorumları aynı stream:comment'e düşer; hangi servise
yazacağını event'teki 'source' söyler.

  ağ / 5xx → exception (worker ACK'lemez → pending kalır → retry)
  UnknownSource → iş KALICI atlanır (ACK)
"""

import requests

from shared.event_bus import SOURCE_BUSINESS, SOURCE_MENU
from shared.internal_token import internal_headers

from workers.nlp_worker.config import settings

HTTP_TIMEOUT = 30  # saniye (BERT çıkarımı CPU'da birkaç saniye sürebilir)


class UnknownSource(Exception):
    """Bilinmeyen/henüz desteklenmeyen source → iş tekrar denenmez, atlanır."""


def classify(text: str) -> list[int]:
    """Metni NLP servisine (BERT) sınıflandırtır → etiket indeksleri (ör. [5,6] ya da [7])."""
    resp = requests.post(
        f"{settings.nlp_service_url}/nlp-api/internal/classify",
        json={"text": text},
        headers=internal_headers(),
        timeout=HTTP_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["labels"]


def write_labels(source: str, target_id: str, comment_id: str, labels: list[int]) -> None:
    """Etiketleri sahibinin internal classify ucuna yazdırır (idempotent orada)."""
    if source == SOURCE_BUSINESS:
        url = f"{settings.business_service_url}/business-api/internal/comments/{comment_id}/classify"
    elif source == SOURCE_MENU:
        url = f"{settings.menu_service_url}/menu-api/internal/comments/{comment_id}/classify"
    else:
        raise UnknownSource(f"bilinmeyen source: {source}")

    resp = requests.post(
        url, json={"labels": labels}, headers=internal_headers(), timeout=HTTP_TIMEOUT
    )
    resp.raise_for_status()   # 4xx/5xx → exception → retry


def refresh_summary(source: str, target_id: str) -> None:
    """#15 — işletmenin yorum özetini tazelemesi için chatbot'un internal ucunu tetikler.

    Yalnızca İŞLETME yorumları için: özet işletme sayfasında gösteriliyor, menü öğesinde
    yok. Menü yorumu gelirse sessizce atlanır.

    Chatbot ucu eşikleri kendi kontrol eder (az yorum / yeterince yeni yorum yok →
    hiçbir şey yapmaz). Yani worker "ne zaman üretilmeli" bilgisini TAŞIMAZ; o karar
    özetin sahibinde durur."""
    if source != SOURCE_BUSINESS:
        return
    resp = requests.post(
        f"{settings.chatbot_service_url}/chatbot/internal/summary/business/{target_id}",
        headers=internal_headers(),
        timeout=HTTP_TIMEOUT,
    )
    resp.raise_for_status()
