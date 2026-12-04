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

HTML GÖVDE (doğrulama maili): mail multipart/alternative gider — düz metin + HTML.
HTML'i gösteren istemci tasarımı (sablonlar/dogrulama.html, Tasarım A "Servis
Tepsisi"), göstermeyen düz metni görür. HTML ek dosya DEĞİLDİR; mailin kendisidir.
"""

import html as html_lib
import re
import smtplib
from email.message import EmailMessage
from pathlib import Path

import requests

from workers.mail_worker.config import settings

SMTP_TIMEOUT = 10        # SMTP asılırsa worker sonsuza kadar beklemesin
HTTP_TIMEOUT = 15        # aynı gerekçe, HTTP tarafı için
CODE_TTL_MIN = 10        # kodun geçerlilik süresi (mail metninde yazıyor; Auth ile aynı)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
GONDEREN_ADI = "Lezzet Kapısı"

# Şablon import anında bir kez okunur: her mailde disk okumasın, dosya eksikse
# worker açılışta patlasın (sessizce düz metne düşmek hatayı gizlerdi).
SABLON_DIZINI = Path(__file__).parent / "sablonlar"
# HTML yorumları atılır: hem mail küçülür hem yorumdaki {{YER_TUTUCU}} adları
# doldurulmaz (yoksa kod kutuları yorumun içine de basılırdı).
DOGRULAMA_SABLONU = re.sub(
    r"<!--.*?-->", "", (SABLON_DIZINI / "dogrulama.html").read_text(encoding="utf-8"), flags=re.S
)

# Tadım görseli. Gmail data: URI'leri engeller; iki yol var:
#   1) MAIL_MASKOT_URL verilmişse → herkese açık URL (her taşıyıcıda çalışır)
#   2) verilmemişse ve taşıyıcı SMTP ise → CID ile maile gömülür (multipart/related);
#      Gmail, Outlook ve iOS Mail gösterir, harici barındırma gerekmez.
#   Brevo + URL yok → görsel basılmaz (Brevo API'si inline CID görseli desteklemiyor).
MASKOT_CID = "tadim"
MASKOT_PNG = (SABLON_DIZINI / "tadim_merhaba_mail.png").read_bytes()

_RAKAM_TD = (
    '<td style="padding:0 4px;"><div class="rakam" style="width:48px;height:60px;'
    'line-height:60px;text-align:center;font-family:Arial,Helvetica,'
    'sans-serif;font-size:30px;font-weight:700;color:#E0461F;background:#FFF0EB;'
    'border:2px solid #FFD9CC;border-radius:12px;">{}</div></td>'
)
_MASKOT_IMG = (
    '<img src="{}" width="150" alt="Tadım el sallıyor" '
    'style="display:block;margin:4px auto -6px;width:150px;max-width:150px;height:auto;border:0;">'
)


# --- taşıyıcılar -----------------------------------------------------------
def _smtp_ile(konu: str, metin: str, alici: str, html: str | None = None) -> None:
    msg = EmailMessage()
    msg["Subject"] = konu
    msg["From"] = settings.mail_gonderen
    msg["To"] = alici
    msg.set_content(metin)                          # düz metin yedek
    if html:
        msg.add_alternative(html, subtype="html")   # → multipart/alternative
        if f"cid:{MASKOT_CID}" in html:
            # HTML parçasını multipart/related yapar, görseli onun yanına koyar.
            msg.get_payload()[1].add_related(
                MASKOT_PNG, maintype="image", subtype="png",
                cid=f"<{MASKOT_CID}>", filename="tadim.png",
            )

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
        server.starttls()                                          # TLS
        server.login(settings.smtp_user, settings.smtp_password)   # Gmail uygulama şifresi
        server.send_message(msg)


def _brevo_ile(konu: str, metin: str, alici: str, html: str | None = None) -> None:
    if not settings.brevo_api_key:
        # Yapılandırma hatası KALICIDIR; retry düzeltmez ama sessizce yutmak da
        # maili kaybetmek olur. Exception → iş pending kalır, 5 denemede DLQ'ya
        # düşer ve loglarda sebep açıkça görünür.
        raise RuntimeError("BREVO_API_KEY tanimli degil (MAIL_SAGLAYICI=brevo)")

    govde = {
        "sender": {"email": settings.mail_gonderen, "name": GONDEREN_ADI},
        "to": [{"email": alici}],
        "subject": konu,
        "textContent": metin,
    }
    if html:
        govde["htmlContent"] = html

    yanit = requests.post(
        BREVO_URL,
        headers={"api-key": settings.brevo_api_key, "Content-Type": "application/json"},
        json=govde,
        timeout=HTTP_TIMEOUT,
    )
    # 4xx genelde kalıcıdır (doğrulanmamış gönderen, geçersiz anahtar) ama burada
    # ayrım yapmıyoruz: her hata retry'a gider, 5. denemede DLQ'da sebebiyle durur.
    if yanit.status_code >= 400:
        raise RuntimeError(f"Brevo gonderim hatasi {yanit.status_code}: {yanit.text[:200]}")


TASIYICILAR = {"smtp": _smtp_ile, "brevo": _brevo_ile}


def _gonder(konu: str, metin: str, alici: str, html: str | None = None) -> None:
    tasiyici = TASIYICILAR.get(settings.mail_saglayici)
    if tasiyici is None:
        raise RuntimeError(
            f"Bilinmeyen MAIL_SAGLAYICI: {settings.mail_saglayici} "
            f"(gecerli: {', '.join(TASIYICILAR)})"
        )
    tasiyici(konu, metin, alici, html=html)


def dogrulama_html(code: str) -> str:
    """Tasarım A şablonunu doldurur. Kod event'ten gelir; yalnız rakam beklense de
    şablona girmeden önce HTML-kaçışlanır (savunma derinliği)."""
    kod = html_lib.escape(code)
    kutular = "".join(_RAKAM_TD.format(html_lib.escape(ch)) for ch in code)
    if settings.mail_maskot_url:
        kaynak = settings.mail_maskot_url
    elif settings.mail_saglayici == "smtp":
        kaynak = f"cid:{MASKOT_CID}"
    else:
        kaynak = None
    maskot = (
        _MASKOT_IMG.format(html_lib.escape(kaynak, quote=True))
        if kaynak
        else '<div style="height:22px;line-height:22px;font-size:0;">&nbsp;</div>'
    )
    return (
        DOGRULAMA_SABLONU
        .replace("{{ON_IZLEME}}", f"Doğrulama kodun: {kod} — {CODE_TTL_MIN} dakika geçerli.")
        .replace("{{MASKOT}}", maskot)
        .replace("{{KOD_KUTULARI}}", kutular)
        .replace("{{KOD}}", kod)
        .replace("{{SURE}}", str(CODE_TTL_MIN))
    )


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
        html=dogrulama_html(code),
    )


def sifirlama_html(code: str) -> str:
    """Şifremi unuttum maili: doğrulama şablonunun aynısı, yalnız başlık ve metinler farklı."""
    return (
        dogrulama_html(code)
        .replace("Lezzet Kapısı — Doğrulama Kodu", "Lezzet Kapısı — Şifre Sıfırlama Kodu")
        .replace("Hoş geldin, kapı aralandı!", "Şifreni yenileyelim")
        .replace("Hesabını açmak için son adım. Bu kodu uygulamaya yaz:",
                 "Şifre sıfırlama isteği aldık. Yeni şifreni belirlemek için bu kodu uygulamaya yaz:")
        .replace(f"Doğrulama kodun: {html_lib.escape(code)}", f"Şifre sıfırlama kodun: {html_lib.escape(code)}")
    )


def send_password_reset_email(to_email: str, code: str) -> None:
    """Şifremi unuttum kodunu gönderir."""
    _gonder(
        "Lezzet Kapısı — Şifre Sıfırlama Kodu",
        "Merhaba,\n\n"
        f"Şifre sıfırlama kodun: {code}\n\n"
        f"Kod {CODE_TTL_MIN} dakika geçerlidir.\n"
        "Bu isteği sen yapmadıysan bu e-postayı yok sayabilirsin; şifren değişmez.",
        to_email,
        html=sifirlama_html(code),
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
