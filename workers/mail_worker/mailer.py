"""
E-posta gönderimi (smtplib) — İKİ tür: doğrulama kodu ve hoş geldin.

C2'den sonra SMTP'ye YALNIZCA burası dokunur; Auth servisi yalnızca kuyruğa iş
bırakır. Böylece HTTP isteği SMTP'yi beklemez (eskiden ~2 sn sürüyor ve DB
transaction'ını açık tutuyordu).

Başarısızsa hata fırlatır → worker iş'i ACK'lemez → pending kalır → retry.
Yani geçici SMTP arızaları kullanıcıya hiç yansımaz.
"""

import smtplib
from email.message import EmailMessage

from workers.mail_worker.config import settings

SMTP_TIMEOUT = 10  # SMTP asılırsa worker sonsuza kadar beklemesin
CODE_TTL_MIN = 10  # kodun geçerlilik süresi (mail metninde yazıyor; Auth ile aynı)


def _gonder(msg: EmailMessage) -> None:
    """Ortak SMTP gönderimi (iki mail türü de bunu kullanır)."""
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
        server.starttls()                                          # TLS
        server.login(settings.smtp_user, settings.smtp_password)   # Gmail uygulama şifresi
        server.send_message(msg)


def send_verification_email(to_email: str, code: str) -> None:
    """E-posta doğrulama kodunu gönderir (kayıt / yeni kod / resend)."""
    msg = EmailMessage()
    msg["Subject"] = "Lezzet Kapısı — E-posta Doğrulama Kodu"
    msg["From"] = settings.smtp_user
    msg["To"] = to_email
    msg.set_content(
        f"Merhaba,\n\n"
        f"Lezzet Kapısı doğrulama kodun: {code}\n\n"
        f"Kod {CODE_TTL_MIN} dakika geçerlidir.\n"
        f"Bu kaydı sen yapmadıysan bu e-postayı yok sayabilirsin."
    )
    _gonder(msg)


def send_welcome_email(to_email: str) -> None:
    """Kişiselleştirme sonrası hoş geldin maili gönderir."""
    msg = EmailMessage()
    msg["Subject"] = "Lezzet Kapısı — Hoş Geldin!"
    msg["From"] = settings.smtp_user
    msg["To"] = to_email
    msg.set_content(
        "Merhaba,\n\n"
        "Kişiselleştirmeni tamamladın — artık Lezzet Kapısı'nın bir üyesisin! 🎉\n"
        "İşletmen keşfedilmeye ve değerlendirilmeye hazır.\n\n"
        "Afiyet olsun,\n"
        "Lezzet Kapısı ekibi"
    )
    _gonder(msg)
