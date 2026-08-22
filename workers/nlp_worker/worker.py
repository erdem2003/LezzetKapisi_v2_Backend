"""
NLP Worker — stream:comment'i tüketir (Redis Streams + Consumer Group).

Döngü, XACK/retry ve DLQ mantığı `shared/consumer.py`'de (üç worker ortak).
Burada yalnızca "bir yorum işi nasıl yapılır" var.

İş: {source, target_id, comment_id, text}. Worker metni NLP servisine (BERT) sınıflandırtır,
sonucu sahibinin internal 'classify' ucuna yazdırır. Yazma İDEMPOTENT (classified=false koşulu)
→ aynı event iki kez işlense de labels çift saymaz.

5 kez üst üste başarısız olan iş stream:comment:dlq'ya taşınır (C3).

Çalıştırma (proje kökünden):
    python -m workers.nlp_worker.worker
"""

import logging
import socket

from shared.consumer import StreamConsumer
from shared.logging_setup import setup_logging
from shared.event_bus import STREAM_COMMENT
from workers.nlp_worker import service_client
from workers.nlp_worker.config import settings
from workers.nlp_worker.service_client import UnknownSource

setup_logging("nlp-worker")   # F4: JSON log; is'in request_id'si consumer tarafindan set edilir
log = logging.getLogger("nlp-worker")

GROUP = "cg-nlp"
CONSUMER = f"nlp-worker-{socket.gethostname()}"


def handle(fields: dict) -> None:
    """Tek işi işler. KALICI durumda sessizce döner (ACK); GEÇİCİ hatada exception (retry)."""
    source = fields.get("source")
    target_id = fields.get("target_id")
    comment_id = fields.get("comment_id")
    text = fields.get("text") or ""
    try:
        labels = service_client.classify(text)
        service_client.write_labels(source, target_id, comment_id, labels)
    except UnknownSource as e:
        log.warning("Atlaniyor (kalici): %s", e)
        return  # kalıcı → ACK
    log.info("Yorum siniflandirildi: source=%s comment=%s labels=%s", source, comment_id, labels)

    # #15 — Etiketler yazıldıktan SONRA yorum özetini tazele. BEST-EFFORT (exception
    # YUTULUR) çünkü asıl iş (sınıflandırma) bitti: burada hata fırlatmak, tüm işi
    # yeniden denetip BERT'i boşuna bir kez daha çalıştırırdı. Özet bir sonraki
    # yorumda zaten yeniden tetiklenir.
    try:
        service_client.refresh_summary(source, target_id)
    except Exception as e:
        log.warning("Ozet tazelenemedi (siniflandirma yine de basarili): %s", e)


def main() -> None:
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=STREAM_COMMENT,
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
