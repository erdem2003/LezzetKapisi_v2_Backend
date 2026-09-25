"""
Audit Worker — stream:audit'i tüketir, admin kararlarını auth_db.admin_denetim'e yazdırır.

NEDEN AYRI AKIŞ: admin kararları üç ayrı serviste veriliyor (auth: askıya alma/duyuru,
business: yorum şikâyeti, message: mesaj şikâyeti). Her servisin auth_db'ye yazması
database-per-service kuralını bozardı; her birinin auth'a senkron HTTP çağırması da auth
düşükken kararın kaydını kaybettirirdi. Kuyruk + tek yazıcı: kayıt kaybolmaz (5 denemeden
sonra stream:audit:dlq), yazma tek yerde.

Worker veritabanına DOKUNMAZ (mail worker ile aynı ilke): auth'un iç ucunu çağırır.
    python -m workers.audit_worker.worker
"""

import logging
import socket

import requests

from shared.consumer import StreamConsumer
from shared.event_bus import EVENT_ADMIN_KARAR, STREAM_AUDIT
from shared.internal_token import internal_headers
from shared.logging_setup import setup_logging
from workers.audit_worker.config import settings

setup_logging("audit-worker")
log = logging.getLogger("audit-worker")

GROUP = "cg-audit"
CONSUMER = f"audit-worker-{socket.gethostname()}"
HTTP_TIMEOUT = 5


def handle(fields: dict) -> None:
    """Kalıcı hata (bilinmeyen tür, bozuk kayıt → 4xx) sessizce ACK; ağ/5xx → exception → retry."""
    if fields.get("type") != EVENT_ADMIN_KARAR:
        log.warning("Bilinmeyen is turu atlaniyor: %s", fields.get("type"))
        return
    resp = requests.post(f"{settings.auth_service_url}/auth/internal/denetim",
                         json=fields, headers=internal_headers(), timeout=HTTP_TIMEOUT)
    if 400 <= resp.status_code < 500:
        log.warning("Denetim kaydi reddedildi (kalici): %s %s", resp.status_code, resp.text[:200])
        return
    resp.raise_for_status()
    log.info("Denetim kaydi yazildi: %s %s", fields.get("islem"), fields.get("hedef_id"))


def main() -> None:
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=STREAM_AUDIT,
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
