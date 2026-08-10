"""
SMTP ile e-posta gönderimi (smtplib) — doğrulama kodu maili.

Not: smtplib BLOKLAYICI (senkron). Async endpoint'te doğrudan çağrılırsa event
loop'u bloklar; bu yüzden endpoint bunu `asyncio.to_thread(...)` ile çağırır.
"""

import smtplib
from email.message import EmailMessage

from services.auth.config import settings

# SMTP asılırsa istek sonsuza kadar beklemesin diye bağlantıya zaman sınırı.
SMTP_TIMEOUT = 10  # saniye
CODE_TTL_MIN = 10  # kodun geçerlilik süresi (mail metninde yazıyor)


def send_verification_email(to_email: str, code: str) -> None:
    """Doğrulama kodunu e-posta ile gönderir. Başarısız olursa hata fırlatır
    (register bunu yakalayıp transaction'ı geri alır → yarım kayıt kalmaz)."""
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

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
        server.starttls()                                        # bağlantıyı şifrele (TLS)
        server.login(settings.smtp_user, settings.smtp_password)  # Gmail uygulama şifresi
        server.send_message(msg)
