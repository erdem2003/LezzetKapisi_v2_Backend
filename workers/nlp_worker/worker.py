"""
NLP Worker — stream:comment'i tüketir (Redis Streams + Consumer Group).

Akış (Rating Worker deseninin aynısı):
  1. XGROUP CREATE (yoksa) — grup: cg-nlp (stream yoksa MKSTREAM ile açar)
  2. Sonsuz döngü:
     a) XAUTOCLAIM → 60 sn askıda kalan (çökmüş worker'dan) pending işleri devral (retry)
     b) XREADGROUP → yeni işleri oku (5 sn blokla)
     c) Her iş: handle → başarı XACK; GEÇİCİ hata → ACK ETME (pending → sonra retry)

İş: {source, target_id, comment_id, text}. Worker metni NLP servisine (BERT) sınıflandırtır,
sonucu sahibinin internal 'classify' ucuna yazdırır. Yazma İDEMPOTENT (classified=false koşulu)
→ aynı event iki kez işlense de labels çift saymaz.

Çalıştırma (proje kökünden):
    python -m workers.nlp_worker.worker
"""

import logging
import socket

import redis
from redis.exceptions import ResponseError

from shared.event_bus import STREAM_COMMENT
from workers.nlp_worker import service_client
from workers.nlp_worker.config import settings
from workers.nlp_worker.service_client import UnknownSource

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("nlp-worker")

GROUP = "cg-nlp"
CONSUMER = f"nlp-worker-{socket.gethostname()}"
BLOCK_MS = 5000          # yeni iş yoksa en fazla 5 sn blokla
IDLE_RETRY_MS = 60_000   # 60 sn askıda kalan pending işi başka worker devralır
BATCH = 10


def ensure_group(r: redis.Redis) -> None:
    """Consumer group'u oluşturur (yoksa). id='0' → grup baştan birikmiş işleri görür."""
    try:
        r.xgroup_create(STREAM_COMMENT, GROUP, id="0", mkstream=True)
        log.info("Consumer group olusturuldu: %s", GROUP)
    except ResponseError as e:
        if "BUSYGROUP" not in str(e):   # zaten varsa sorun değil
            raise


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


def process(r: redis.Redis, msg_id: str, fields: "dict | None") -> None:
    """handle + ACK. GEÇİCİ hata (servis down) → ACK ETME → pending kalır → retry."""
    if not fields:   # xautoclaim silinmiş mesaj için boş döndürebilir
        r.xack(STREAM_COMMENT, GROUP, msg_id)
        return
    try:
        handle(fields)
        r.xack(STREAM_COMMENT, GROUP, msg_id)
    except Exception as e:
        log.error("Is islenemedi (retry edilecek) id=%s: %s", msg_id, e)


def main() -> None:
    r = redis.from_url(settings.redis_queue_url, decode_responses=True)
    ensure_group(r)
    log.info("NLP worker basladi. consumer=%s", CONSUMER)

    while True:
        # a) çökmüş/askıda kalan işleri devral (retry)
        try:
            _next, claimed, _deleted = r.xautoclaim(
                STREAM_COMMENT, GROUP, CONSUMER,
                min_idle_time=IDLE_RETRY_MS, start_id="0-0", count=BATCH,
            )
            for msg_id, fields in claimed:
                process(r, msg_id, fields)
        except ResponseError as e:
            log.error("xautoclaim hatasi: %s", e)

        # b) yeni işleri oku (bloklayarak)
        resp = r.xreadgroup(GROUP, CONSUMER, {STREAM_COMMENT: ">"}, count=BATCH, block=BLOCK_MS)
        for _stream, messages in resp or []:
            for msg_id, fields in messages:
                process(r, msg_id, fields)


if __name__ == "__main__":
    main()
