"""
Mail Worker — stream:mail'i tüketir (Redis Streams + Consumer Group).

Akış:
  1. XGROUP CREATE (yoksa) — grup: cg-mail  (stream yoksa MKSTREAM ile açar)
  2. Sonsuz döngü:
     a) XAUTOCLAIM → 60 sn'dir işlenmemiş (çökmüş worker'dan kalan) pending işleri devral (retry)
     b) XREADGROUP → yeni işleri oku (5 sn blokla)
     c) Her iş: handle → başarı XACK; GEÇİCİ hata → ACK ETME (pending kalır → sonra retry)

İzolasyon: yalnızca stream:mail okunur (başka stream görülmez).
İş türleri: mail.verification (doğrulama kodu) · mail.welcome (hoş geldin).

C2'den sonra SMTP'ye YALNIZCA bu worker dokunur — Auth servisi yalnızca iş bırakır.
Teslim: at-least-once → nadiren aynı mail iki kez gidebilir (kabul edilebilir;
ileride "gönderildi" işaretiyle bire-bir yapılabilir).

Çalıştırma (proje kökünden):
    python -m workers.mail_worker.worker
"""

import logging
import socket

import redis
from redis.exceptions import ResponseError

from shared.event_bus import STREAM_MAIL, EVENT_MAIL_VERIFICATION, EVENT_MAIL_WELCOME
from workers.mail_worker import auth_client, mailer
from workers.mail_worker.auth_client import CredentialNotFound
from workers.mail_worker.config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mail-worker")

GROUP = "cg-mail"
CONSUMER = f"mail-worker-{socket.gethostname()}"
BLOCK_MS = 5000          # yeni iş yoksa en fazla 5 sn blokla
IDLE_RETRY_MS = 60_000   # 60 sn askıda kalan pending işi başka worker devralır
BATCH = 10


def ensure_group(r: redis.Redis) -> None:
    """Consumer group'u oluşturur (yoksa). id='0' → grup baştan tüm birikmiş işleri görür."""
    try:
        r.xgroup_create(STREAM_MAIL, GROUP, id="0", mkstream=True)
        log.info("Consumer group olusturuldu: %s", GROUP)
    except ResponseError as e:
        if "BUSYGROUP" not in str(e):   # zaten varsa sorun değil
            raise


def _dogrulama_maili(fields: dict) -> None:
    """mail.verification → {"email", "code"}. Kod event'te taşınır çünkü DB'de yalnızca
    SHA-256 hash'i var (düz metin geri üretilemez)."""
    email = fields.get("email")
    code = fields.get("code")
    if not email or not code:
        log.warning("Eksik alanli dogrulama isi atlaniyor: %s", fields)
        return  # kalıcı → ACK (tekrar denemek düzeltmez)

    mailer.send_verification_email(email, code)   # SMTP hatası → exception → retry
    log.info("Dogrulama kodu maili islendi: %s", email)


def _hos_geldin_maili(fields: dict) -> None:
    """mail.welcome → {"sub_id"}. E-posta Auth'tan çözülür (tek kaynak: auth_db.credentials)."""
    sub_id = fields.get("sub_id")
    try:
        email = auth_client.get_email_by_id(sub_id)
    except CredentialNotFound:
        log.warning("Kimlik yok, is atlaniyor: sub_id=%s", sub_id)
        return  # kalıcı → ACK

    mailer.send_welcome_email(email)         # SMTP/Auth erişilemezse exception → retry
    log.info("Hos geldin maili islendi: sub_id=%s", sub_id)


# İş türü → işleyici. Yeni mail türü eklemek = buraya bir satır.
HANDLERS = {
    EVENT_MAIL_VERIFICATION: _dogrulama_maili,
    EVENT_MAIL_WELCOME: _hos_geldin_maili,
}


def handle(fields: dict) -> None:
    """Tek işi işler. KALICI durumda sessizce döner (ACK edilir); GEÇİCİ hatada exception (retry)."""
    job_type = fields.get("type")
    handler = HANDLERS.get(job_type)
    if handler is None:
        log.warning("Bilinmeyen is turu atlaniyor: %s", job_type)
        return  # kalıcı → ACK

    handler(fields)


def process(r: redis.Redis, msg_id: str, fields: "dict | None") -> None:
    """handle + ACK. GEÇİCİ hata (SMTP/Auth down) → ACK ETME → pending kalır → retry."""
    if not fields:   # xautoclaim silinmiş mesaj için boş döndürebilir
        r.xack(STREAM_MAIL, GROUP, msg_id)
        return
    try:
        handle(fields)
        r.xack(STREAM_MAIL, GROUP, msg_id)
    except Exception as e:
        log.error("Is islenemedi (retry edilecek) id=%s: %s", msg_id, e)


def main() -> None:
    r = redis.from_url(settings.redis_queue_url, decode_responses=True)
    ensure_group(r)
    log.info("Mail worker basladi. consumer=%s", CONSUMER)

    while True:
        # a) çökmüş/askıda kalan işleri devral (retry)
        try:
            _next, claimed, _deleted = r.xautoclaim(
                STREAM_MAIL, GROUP, CONSUMER,
                min_idle_time=IDLE_RETRY_MS, start_id="0-0", count=BATCH,
            )
            for msg_id, fields in claimed:
                process(r, msg_id, fields)
        except ResponseError as e:
            log.error("xautoclaim hatasi: %s", e)

        # b) yeni işleri oku (bloklayarak)
        resp = r.xreadgroup(GROUP, CONSUMER, {STREAM_MAIL: ">"}, count=BATCH, block=BLOCK_MS)
        for _stream, messages in resp or []:
            for msg_id, fields in messages:
                process(r, msg_id, fields)


if __name__ == "__main__":
    main()
