"""
Mail Worker — stream:mail'i tüketir (Redis Streams + Consumer Group).

Döngü, XACK/retry ve DLQ mantığı `shared/consumer.py`'de (üç worker ortak).
Burada yalnızca "bir mail işi nasıl yapılır" var.

İzolasyon: yalnızca stream:mail okunur (başka stream görülmez).
İş türleri: mail.verification (doğrulama kodu) · mail.welcome (hoş geldin) · mail.sifre_sifirlama (şifremi unuttum kodu).

C2'den sonra SMTP'ye YALNIZCA bu worker dokunur — Auth servisi yalnızca iş bırakır.
Teslim: at-least-once → nadiren aynı mail iki kez gidebilir (kabul edilebilir).
5 kez üst üste başarısız olan iş stream:mail:dlq'ya taşınır (C3).

Çalıştırma (proje kökünden):
    python -m workers.mail_worker.worker
"""

import logging
import socket

from shared.consumer import StreamConsumer
from shared.logging_setup import setup_logging
from shared.event_bus import STREAM_MAIL, EVENT_MAIL_VERIFICATION, EVENT_MAIL_WELCOME, EVENT_MAIL_SIFRE_SIFIRLAMA
from workers.mail_worker import auth_client, mailer
from workers.mail_worker.auth_client import CredentialNotFound
from workers.mail_worker.config import settings

setup_logging("mail-worker")   # F4: JSON log; is'in request_id'si consumer tarafindan set edilir
log = logging.getLogger("mail-worker")

GROUP = "cg-mail"
CONSUMER = f"mail-worker-{socket.gethostname()}"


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


def _sifirlama_maili(fields: dict) -> None:
    """mail.sifre_sifirlama → {"email", "code"} (doğrulama koduyla aynı biçim)."""
    email = fields.get("email")
    code = fields.get("code")
    if not email or not code:
        log.warning("Eksik alanli sifirlama isi atlaniyor")
        return
    mailer.send_password_reset_email(email, code)
    log.info("Sifre sifirlama maili islendi: %s", email)


# İş türü → işleyici. Yeni mail türü eklemek = buraya bir satır.
HANDLERS = {
    EVENT_MAIL_VERIFICATION: _dogrulama_maili,
    EVENT_MAIL_WELCOME: _hos_geldin_maili,
    EVENT_MAIL_SIFRE_SIFIRLAMA: _sifirlama_maili,
}


def handle(fields: dict) -> None:
    """Tek işi işler. KALICI durumda sessizce döner (ACK edilir); GEÇİCİ hatada exception (retry)."""
    job_type = fields.get("type")
    handler = HANDLERS.get(job_type)
    if handler is None:
        log.warning("Bilinmeyen is turu atlaniyor: %s", job_type)
        return  # kalıcı → ACK

    handler(fields)


def main() -> None:
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=STREAM_MAIL,
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
