"""
Hoş geldin maili gönderimi (smtplib) — Auth'un doğrulama mailer'ıyla aynı desen.
Başarısızsa hata fırlatır (worker iş'i ACK'lemez → retry eder).
"""

import smtplib
from email.message import EmailMessage

from workers.mail_worker.config import settings

SMTP_TIMEOUT = 10  # SMTP asılırsa worker sonsuza kadar beklemesin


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

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
        server.starttls()                                          # TLS
        server.login(settings.smtp_user, settings.smtp_password)   # Gmail uygulama şifresi
        server.send_message(msg)
