"""
E-posta gönderimi — İKİ tür (doğrulama kodu, hoş geldin), İKİ taşıyıcı (SMTP, HTTP API).

C2'den sonra e-posta gönderimine YALNIZCA burası dokunur; Auth servisi yalnızca kuyruğa
iş bırakır. Böylece HTTP isteği gönderimi beklemez (eskiden ~2 sn sürüyor ve DB
transaction'ını açık tutuyordu).

Başarısızsa hata fırlatır → worker iş'i ACK'lemez → pending kalır → retry.
Yani geçici arızalar kullanıcıya hiç yansımaz.

NEDEN İKİ TAŞIYICI (MAIL_SAGLAYICI env'i):
  smtp  → varsayılan. Lokal geliştirme, docker-compose ve Kubernetes'te kullanılır.
  brevo → Render gibi giden SMTP portlarını (25/465/587) KAPATAN platformlar için.
          Orada `smtplib` bağlantısı "[Errno 101] Network is unreachable" ile ölür;
          sorun kodda değil, ağ politikasındadır. Brevo aynı işi 443 üzerinden
          HTTPS ile yapar, dolayısıyla engele takılmaz.

Mail METNİ ve iş mantığı iki taşıyıcıda da aynıdır — değişen yalnızca taşıma katmanı.
"""

import smtplib
from email.message import EmailMessage

import requests

from workers.mail_worker.config import settings

SMTP_TIMEOUT = 10        # SMTP asılırsa worker sonsuza kadar beklemesin
HTTP_TIMEOUT = 15        # aynı gerekçe, HTTP tarafı için
CODE_TTL_MIN = 10        # kodun geçerlilik süresi (mail metninde yazıyor; Auth ile aynı)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
GONDEREN_ADI = "Lezzet Kapısı"


# --- taşıyıcılar -----------------------------------------------------------
def _smtp_ile(konu: str, metin: str, alici: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = konu
    msg["From"] = settings.mail_gonderen
    msg["To"] = alici
    msg.set_content(metin)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
        server.starttls()                                          # TLS
        server.login(settings.smtp_user, settings.smtp_password)   # Gmail uygulama şifresi
        server.send_message(msg)


def _brevo_ile(konu: str, metin: str, alici: str) -> None:
    if not settings.brevo_api_key:
        # Yapılandırma hatası KALICIDIR; retry düzeltmez ama sessizce yutmak da
        # maili kaybetmek olur. Exception → iş pending kalır, 5 denemede DLQ'ya
        # düşer ve loglarda sebep açıkça görünür.
        raise RuntimeError("BREVO_API_KEY tanimli degil (MAIL_SAGLAYICI=brevo)")

    yanit = requests.post(
        BREVO_URL,
        headers={"api-key": settings.brevo_api_key, "Content-Type": "application/json"},
        json={
            "sender": {"email": settings.mail_gonderen, "name": GONDEREN_ADI},
            "to": [{"email": alici}],
            "subject": konu,
            "textContent": metin,
        },
        timeout=HTTP_TIMEOUT,
    )
    # 4xx genelde kalıcıdır (doğrulanmamış gönderen, geçersiz anahtar) ama burada
    # ayrım yapmıyoruz: her hata retry'a gider, 5. denemede DLQ'da sebebiyle durur.
    if yanit.status_code >= 400:
        raise RuntimeError(f"Brevo gonderim hatasi {yanit.status_code}: {yanit.text[:200]}")


TASIYICILAR = {"smtp": _smtp_ile, "brevo": _brevo_ile}


def _gonder(konu: str, metin: str, alici: str) -> None:
    tasiyici = TASIYICILAR.get(settings.mail_saglayici)
    if tasiyici is None:
        raise RuntimeError(
            f"Bilinmeyen MAIL_SAGLAYICI: {settings.mail_saglayici} "
            f"(gecerli: {', '.join(TASIYICILAR)})"
        )
    tasiyici(konu, metin, alici)


# --- mail türleri ----------------------------------------------------------
def send_verification_email(to_email: str, code: str) -> None:
    """E-posta doğrulama kodunu gönderir (kayıt / yeni kod / resend)."""
    _gonder(
        "Lezzet Kapısı — E-posta Doğrulama Kodu",
        f"Merhaba,\n\n"
        f"Lezzet Kapısı doğrulama kodun: {code}\n\n"
        f"Kod {CODE_TTL_MIN} dakika geçerlidir.\n"
        f"Bu kaydı sen yapmadıysan bu e-postayı yok sayabilirsin.",
        to_email,
    )


def send_welcome_email(to_email: str) -> None:
    """Kişiselleştirme sonrası hoş geldin maili gönderir."""
    _gonder(
        "Lezzet Kapısı — Hoş Geldin!",
        "Merhaba,\n\n"
        "Kişiselleştirmeni tamamladın — artık Lezzet Kapısı'nın bir üyesisin! 🎉\n"
        "İşletmen keşfedilmeye ve değerlendirilmeye hazır.\n\n"
        "Afiyet olsun,\n"
        "Lezzet Kapısı ekibi",
        to_email,
    )
