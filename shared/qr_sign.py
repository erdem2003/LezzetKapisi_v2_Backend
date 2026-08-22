"""
İşletme QR kodunun imzalanması ve doğrulanması (#47).

NE İŞE YARAR: Masaya yapıştırılan QR'ın gerçekten O işletmeye ait olduğunu kanıtlar.
QR'ın içinde imzalı bir metin taşınır:

    lezzetkapisi://checkin?b=<business_id>&sig=<HMAC-SHA256(business_id, SIR)>

Kullanıcı `b=` kısmini degistirip baska bir isletmenin QR'ini UYDURAMAZ, cunku yeni
imzayi hesaplamak icin sunucudaki sir gerekir.

QR SABITTIR — bir kez basilir, bir daha degismez. Donen/TOTP QR REDDEDILDI: ekran ya da
tablet gerektirir, bir esnaf lokantasinin masasinda oyle bir cihaz yoktur.

"Peki QR'in fotografi cekilip paylasilirsa?" — ZARARSIZ. QR tek basina yetmez;
check-in ayrica KONUM da ister (ST_DWithin). Evdeki kisi QR metnine sahip olsa bile
mesafe testini gecemez. Tasarimin guzelligi burada: sabit sirri, degisken konum korur.

Sir nereden gelir: QR_SIGNING_SECRET env (K8s Secret / .env). Repoya yazilmaz.
INTERNAL_TOKEN'dan AYRI bir sir: biri servisler-arasi guven, digeri son kullaniciya
ulasan bir veri. Birinin sizmasi digerini dusurmemeli.

Desen `shared/internal_auth.py` ile ayni: karsilastirma `compare_digest` ile yapilir
(zamanlama saldirisi), yapilandirma eksikse ACIK BIRAKILMAZ.
"""

import hashlib
import hmac
import os
from urllib.parse import parse_qs, urlparse

# QR icerigindeki sema. Mobil tarafta deep link olarak da kullanilir.
QR_SCHEME = "lezzetkapisi"
QR_HOST = "checkin"

# Imza uzunlugu: HMAC-SHA256'nin hex hali 64 karakter. Kisaltilmadi — QR'a sigiyor
# ve kisaltmak brute-force marjini daraltmaktan baska bir sey yapmazdi.
_SIG_LEN = 64


def _secret() -> str:
    """Imzalama sirri. Her cagrida okunur (test icinde monkeypatch edilebilsin)."""
    return os.getenv("QR_SIGNING_SECRET", "")


def sign(business_id: str) -> str:
    """business_id icin HMAC-SHA256 imzasi (hex).

    Sir tanimli degilse ValueError — sessizce bos imza uretmek, dogrulamayi
    kapatmak olurdu (fail-closed).
    """
    sir = _secret()
    if not sir:
        raise ValueError("QR_SIGNING_SECRET tanimlanmamis; QR uretilemez.")
    return hmac.new(sir.encode(), str(business_id).encode(), hashlib.sha256).hexdigest()


def verify(business_id: str, signature: str | None) -> bool:
    """Imza bu business_id'ye mi ait? Sir yoksa ya da imza yoksa False (fail-closed)."""
    if not signature or len(signature) != _SIG_LEN:
        return False
    try:
        beklenen = sign(business_id)
    except ValueError:
        return False
    return hmac.compare_digest(beklenen, signature)


def build_payload(business_id: str) -> str:
    """QR'a gomulecek tam metin. Mobil bunu ZXing ile kareye cizer.

    #36 — BU QR IKI ISI BIRDEN YAPAR. Masadaki kod okutuldugunda mobil:
      1. isletmenin MENU sayfasini puanlariyla acar  (#36 QR menu)
      2. ayni ekranda "ziyaretini dogrula" teklifini gosterir  (#46 check-in)

    ISLETMEYE IKINCI BIR QR BASTIRMIYORUZ — bilincli. Iki ayri kod (biri menu, biri
    check-in) masada iki etiket, kullanicida "hangisini okutayim?" tereddudu ve
    isletmede iki kez baski demekti. Tek kod, iki islev: hangisini isterse onu yapar.

    Deep link olarak da bu adres kullanilir (AndroidManifest intent-filter)."""
    return f"{QR_SCHEME}://{QR_HOST}?b={business_id}&sig={sign(business_id)}"


def parse_payload(payload: str) -> tuple[str, str] | None:
    """Okutulan QR metnini (business_id, imza) olarak ayristirir; bozuksa None.

    Mobil metni oldugu gibi gonderebilsin diye burada duruyor: istemcinin ayristirma
    yapmasi, ayristirma hatasinin sunucuda gorunmemesi demekti.
    """
    try:
        u = urlparse(payload)
    except ValueError:
        return None
    if u.scheme != QR_SCHEME or u.netloc != QR_HOST:
        return None
    q = parse_qs(u.query)
    bid = (q.get("b") or [""])[0]
    sig = (q.get("sig") or [""])[0]
    if not bid or not sig:
        return None
    return bid, sig
