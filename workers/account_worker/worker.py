"""
Account Worker — stream:account_deleted'i tüketir (#18, KVKK).

Döngü, XACK/retry ve DLQ mantığı `shared/consumer.py`'de (dört worker ortak).
Burada yalnızca "bir hesap silme işi nasıl yapılır" var — ~10 satır.

İş: {sub_id, role}. Worker her servisin KENDİ internal silme ucunu HTTP ile çağırır;
hiçbir veritabanına dokunmaz (database-per-service).

NEDEN AYRI STREAM: §5.1 izolasyon kuralı — Rating/NLP/Mail worker'ları bu işi HİÇ görmez.
Her iş türü kendi stream'inde, her worker yalnızca kendi stream'inde.

İDEMPOTENT: silme uçlarının hepsi "kayıt yoksa da 204" davranışında, bu yüzden aynı event
iki kez işlenirse (at-least-once teslim) sonuç değişmez.

5 kez üst üste başarısız olan iş stream:account_deleted:dlq'ya taşınır (C3) — yani bir
silme isteği SESSİZCE kaybolmaz; DLQ'da durur ve `python -m scripts.dlq` ile görülür.

Çalıştırma (proje kökünden):
    python -m workers.account_worker.worker
"""

import logging
import socket

from shared.consumer import StreamConsumer
from shared.event_bus import STREAM_ACCOUNT_DELETED
from shared.logging_setup import setup_logging
from workers.account_worker import service_client
from workers.account_worker.config import settings

setup_logging("account-worker")   # F4: JSON log; is'in request_id'si consumer tarafindan set edilir
log = logging.getLogger("account-worker")

GROUP = "cg-account"
CONSUMER = f"account-worker-{socket.gethostname()}"


def handle(fields: dict) -> None:
    """Tek işi işler. KALICI durumda sessizce döner (ACK); GEÇİCİ hatada exception (retry)."""
    sub_id = fields.get("sub_id")
    role = fields.get("role") or ""
    if not sub_id:
        log.warning("Eksik alanli silme isi atlaniyor: %s", fields)
        return  # kalıcı → ACK (tekrar denemek düzeltmez)

    service_client.purge(sub_id, role)
    log.info("Hesap verileri silindi: sub_id=%s role=%s", sub_id, role)


def main() -> None:
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=STREAM_ACCOUNT_DELETED,
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
