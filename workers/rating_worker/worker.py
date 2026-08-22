"""
Rating Worker — stream:star VE stream:price'ı tüketir (Redis Streams + Consumer Group).

Yıldız ve fiyat/performans oyları AYNI şekilde ele alınır: ikisi de ilgili servise
istatistiği yeniden hesaplatır (recompute idempotent olduğu için hangi stream
tetiklerse tetiklesin sonuç aynı). Stream'lerin AYRI olması ileride ayrı
ölçekleme/izleme içindir (event_bus tasarımı).

Döngü, XACK/retry ve DLQ mantığı `shared/consumer.py`'de (üç worker ortak).
Burada yalnızca "bir rating işi nasıl yapılır" var.

İş: {source, target_id}. Worker DEĞER hesaplamaz — sahibin internal ucuna "yeniden hesapla"
dedirtir; o servis kaynak tablolardan istatistiği üretir. İDEMPOTENT (baştan hesap) → aynı
event iki kez işlense de sonuç aynı.

5 kez üst üste başarısız olan iş stream:star:dlq / stream:price:dlq'ya taşınır (C3).

Çalıştırma (proje kökünden):
    python -m workers.rating_worker.worker
"""

import logging
import socket

from shared.consumer import StreamConsumer
from shared.logging_setup import setup_logging
from shared.event_bus import STREAM_PRICE, STREAM_STAR
from workers.rating_worker import service_client
from workers.rating_worker.config import settings
from workers.rating_worker.service_client import UnknownSource

setup_logging("rating-worker")   # F4: JSON log; is'in request_id'si consumer tarafindan set edilir
log = logging.getLogger("rating-worker")

GROUP = "cg-rating"
CONSUMER = f"rating-worker-{socket.gethostname()}"
STREAMS = (STREAM_STAR, STREAM_PRICE)   # yıldız + fiyat/performans → aynı recompute


def handle(fields: dict) -> None:
    """Tek işi işler. KALICI durumda sessizce döner (ACK); GEÇİCİ hatada exception (retry)."""
    source = fields.get("source")
    target_id = fields.get("target_id")
    try:
        service_client.recompute(source, target_id)
    except UnknownSource as e:
        log.warning("Atlaniyor (kalici): %s", e)
        return  # kalıcı → ACK
    log.info("Rating yeniden hesaplandi: source=%s target=%s", source, target_id)


def main() -> None:
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=STREAMS,
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
