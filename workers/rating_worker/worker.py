"""
Rating Worker — stream:star VE stream:price'ı tüketir (Redis Streams + Consumer Group).

Yıldız ve fiyat/performans oyları AYNI şekilde ele alınır: ikisi de menu_stats'ı yeniden
hesaplatır (recompute idempotent olduğu için hangi stream tetiklerse tetiklesin sonuç aynı).
Her stream'in AYRI olması, ileride ayrı ölçekleme/izleme için (event_bus tasarımı).

Akış (Mail Worker deseninin aynısı):
  1. XGROUP CREATE (yoksa) — her stream için grup: cg-rating (stream yoksa MKSTREAM ile açar)
  2. Sonsuz döngü:
     a) XAUTOCLAIM → 60 sn askıda kalan (çökmüş worker'dan) pending işleri devral (retry)
     b) XREADGROUP → tüm stream'lerden yeni işleri oku (5 sn blokla)
     c) Her iş: handle → başarı XACK; GEÇİCİ hata → ACK ETME (pending → sonra retry)

İş: {source, target_id}. Worker DEĞER hesaplamaz — sahibin internal ucuna "yeniden hesapla"
dedirtir; o servis kaynak tablolardan menu_stats'ı üretir. İDEMPOTENT (baştan hesap) → aynı
event iki kez işlense de sonuç aynı.

Çalıştırma (proje kökünden):
    python -m workers.rating_worker.worker
"""

import logging
import socket

import redis
from redis.exceptions import ResponseError

from shared.event_bus import STREAM_PRICE, STREAM_STAR
from workers.rating_worker import service_client
from workers.rating_worker.config import settings
from workers.rating_worker.service_client import UnknownSource

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rating-worker")

GROUP = "cg-rating"
CONSUMER = f"rating-worker-{socket.gethostname()}"
STREAMS = (STREAM_STAR, STREAM_PRICE)   # yıldız + fiyat/performans → aynı recompute
BLOCK_MS = 5000          # yeni iş yoksa en fazla 5 sn blokla
IDLE_RETRY_MS = 60_000   # 60 sn askıda kalan pending işi başka worker devralır
BATCH = 10


def ensure_group(r: redis.Redis) -> None:
    """Her stream için consumer group'u oluşturur (yoksa). id='0' → grup baştan birikmiş işleri görür."""
    for stream in STREAMS:
        try:
            r.xgroup_create(stream, GROUP, id="0", mkstream=True)
            log.info("Consumer group olusturuldu: %s @ %s", GROUP, stream)
        except ResponseError as e:
            if "BUSYGROUP" not in str(e):   # zaten varsa sorun değil
                raise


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


def process(r: redis.Redis, stream: str, msg_id: str, fields: "dict | None") -> None:
    """handle + ACK (mesajın geldiği stream'e). GEÇİCİ hata → ACK ETME → pending kalır → retry."""
    if not fields:   # xautoclaim silinmiş mesaj için boş döndürebilir
        r.xack(stream, GROUP, msg_id)
        return
    try:
        handle(fields)
        r.xack(stream, GROUP, msg_id)
    except Exception as e:
        log.error("Is islenemedi (retry edilecek) stream=%s id=%s: %s", stream, msg_id, e)


def main() -> None:
    r = redis.from_url(settings.redis_queue_url, decode_responses=True)
    ensure_group(r)
    log.info("Rating worker basladi. consumer=%s streams=%s", CONSUMER, ",".join(STREAMS))

    while True:
        # a) çökmüş/askıda kalan işleri devral (retry) — her stream ayrı
        for stream in STREAMS:
            try:
                _next, claimed, _deleted = r.xautoclaim(
                    stream, GROUP, CONSUMER,
                    min_idle_time=IDLE_RETRY_MS, start_id="0-0", count=BATCH,
                )
                for msg_id, fields in claimed:
                    process(r, stream, msg_id, fields)
            except ResponseError as e:
                log.error("xautoclaim hatasi (%s): %s", stream, e)

        # b) yeni işleri oku (tüm stream'lerden, bloklayarak)
        resp = r.xreadgroup(GROUP, CONSUMER, {s: ">" for s in STREAMS}, count=BATCH, block=BLOCK_MS)
        for stream, messages in resp or []:
            for msg_id, fields in messages:
                process(r, stream, msg_id, fields)


if __name__ == "__main__":
    main()
