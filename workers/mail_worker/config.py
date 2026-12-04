"""
Mail Worker ayarları.

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:mail'i tüketmek için
  - AUTH_SERVICE_URL                   → sub_id → email çözmek için
  - MAIL_SAGLAYICI                     → "smtp" (varsayilan) | "brevo"
  - SMTP_*                             → smtp taşıyıcısı
  - BREVO_API_KEY                      → brevo taşıyıcısı (Render gibi SMTP'si kapalı ortamlar)
  - MAIL_FROM                          → gönderen adres (verilmezse SMTP_USER)
  - MAIL_MASKOT_URL                    → HTML maildeki Tadım görselinin herkese açık URL'si
                                         (verilmezse mail görselsiz gider, bozulmaz)
"""

import os

from shared.config import BaseConfig


class MailWorkerConfig(BaseConfig):
    auth_service_url = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")

    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")

    # Taşıyıcı seçimi. Render giden SMTP portlarını kapattığı için orada "brevo".
    # Compose ve K8s'te env verilmez → "smtp" ile eski davranış aynen sürer.
    mail_saglayici = os.getenv("MAIL_SAGLAYICI", "smtp").lower()
    brevo_api_key = os.getenv("BREVO_API_KEY")

    # Gönderen adres: SMTP'de giriş yapılan hesap, Brevo'da doğrulanmış gönderen.
    # İkisi de aynı adres olabildiği için varsayılanı SMTP_USER.
    mail_gonderen = os.getenv("MAIL_FROM") or os.getenv("SMTP_USER")

    # HTML mailde Tadım görseli. Gmail data: URI görselleri engellediği için görsel
    # herkese açık bir URL'den gelmeli (ör. GCS bucket'ına yüklenmiş
    # sablonlar/tadim_merhaba_mail.png). Boşsa görsel satırı hiç basılmaz.
    mail_maskot_url = os.getenv("MAIL_MASKOT_URL", "").strip()


settings = MailWorkerConfig()
