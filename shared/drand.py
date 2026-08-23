"""
drand (League of Entropy) kamusal rastgelelik istemcisi — #51 §5.3'teki kalan
boşluğu kapatan OPSİYONEL katman: commit-reveal (cekilis.md §5.1) yayınlanan
katılımcı listesi verildiğinde seçim fonksiyonunun eğilmediğini kanıtlar ama
şunu KANITLAMAZ — platformun kendisi tohumu baştan bildiği için katılımlar
geldikçe skorları hesaplayıp kendi hesabını öğüterek ilk N'e sokabilir.

Bunu kapatan fikir: taahhüt anında HENÜZ VAR OLMAYAN bir kamusal rastgelelik
karıştırılır — final_seed = HMAC(seed, drand_round_degeri). drand ağı, round'un
İÇERİĞİNİ üretilme anına kadar KİMSE bilemeyecek şekilde tasarlanmıştır (çok
sayıda bağımsız düğümün imzalarının birleşimi) — platform dahil. Round NE ZAMAN
üretileceği (genesis_time + period) önceden bellidir, ama İÇERİĞİ değildir; bu
yüzden taahhüt anında bir round'u "rezerve etmek" platformun sonucu önceden
hesaplamasını imkânsız kılar.

BİLEREK BLS imza doğrulaması YAPILMIYOR — yalnızca drand'in herkese açık HTTP
API'sinden `randomness` alanı okunur. Bu depodaki "sahteciliği imkânsız
kılmıyoruz, maliyetini artırıyoruz" felsefesiyle aynı (cekilis.md §8): bu
katmanı atlatmak isteyen biri hem drand'in kendi güvenlik modelini (bağımsız
düğümlerin imza birleşimi) hem de HTTPS'i kırmalı — BLS doğrulama kütüphanesi
eklemenin karmaşılığı/bağımlılık maliyeti bu bitirme projesinin kapsamında
karşılığını vermiyor. Katman mutlak kriptografik ispat değil, kaynak paylaşımını
ARTIRAN bir güçlendirme.

Bu modül `shared/qr_sign.py` ile AYNI üsluptadır: saf, FastAPI'siz, tek dış
bağımlılığı httpx. Herhangi bir ağ/format hatası exception FIRLATMAZ, None
döner — çağıran taraf (routers/cekilis.py) best-effort ele alır ve erişilemezse
tohum-tek moduna düşer; bu düşüş SESSİZCE değil `drand_kullanildi` alanıyla
KAYDA GEÇER (cekilis.md §5.3), gizlenmez.

Sabit/hardcode zincir parametresi YOK: drand'in genesis_time/period değerleri
zamanla değişebilir (zincir yenilenmesi/anahtar rotasyonu), bu yüzden her hesap
`/info`'dan taze okunur. 60 sn'lik modül-içi bellek önbelleği YALNIZCA
performans için — zorunlu değil; aynı worker döngüsünde art arda birçok çekiliş
işlenirken her seferinde ağa çıkılmasın diye eklendi.
"""

import math
import time

import httpx

_INFO_URL = "https://api.drand.sh/info"
_PUBLIC_URL = "https://api.drand.sh/public/{round_no}"
_TIMEOUT_S = 3

# --- /info önbelleği (opsiyonel, 60 sn TTL) --------------------------------
_info_onbellek: dict | None = None
_info_onbellek_zamani = 0.0
_INFO_TTL_S = 60.0


async def _zincir_bilgisi() -> dict | None:
    """drand zincirinin GÜNCEL genesis_time/period değerlerini döner.

    Sabit değer kullanmıyoruz: zincir parametreleri değişebilir. Hata/zaman
    aşımında None — bu bir yardımcı fonksiyon, dışarıdan çağrılmaz."""
    global _info_onbellek, _info_onbellek_zamani
    simdi = time.monotonic()
    if _info_onbellek is not None and simdi - _info_onbellek_zamani < _INFO_TTL_S:
        return _info_onbellek
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.get(_INFO_URL)
        resp.raise_for_status()
        veri = resp.json()
        bilgi = {"genesis_time": int(veri["genesis_time"]), "period": int(veri["period"])}
    except Exception:
        return None
    _info_onbellek, _info_onbellek_zamani = bilgi, simdi
    return bilgi


async def round_for_time(target_unix: float) -> int | None:
    """Verilen hedef zamana denk gelecek drand round numarasını hesaplar.

    round = ceil((target_unix - genesis_time) / period). Çekiliş açılırken
    `katilim_bitis` hedef zaman olarak verilir: o an İÇİN henüz var olmayan
    ama NE ZAMAN üretileceği belli bir round taahhüt edilmiş olur. Ağ/format
    hatasında (drand erişilemez, beklenmeyen yanıt) None döner — exception
    FIRLATMAZ, çağıran taraf best-effort ele alır."""
    bilgi = await _zincir_bilgisi()
    if bilgi is None:
        return None
    period = bilgi["period"]
    if period <= 0:
        return None
    try:
        return max(1, math.ceil((target_unix - bilgi["genesis_time"]) / period))
    except Exception:
        return None


async def fetch_randomness(round_no: int) -> bytes | None:
    """Belirtilen round'un kamusal rastgeleliğini (`randomness`, hex) bytes olarak döner.

    Round henüz üretilmediyse (gelecekteki bir round'a erken sorgu) drand
    400/404 döner — bu da None'a çevrilir, exception FIRLATMAZ. Çağıran taraf
    (çekiliş anında) bunu "drand şu an erişilemez, tohum-tek moduna düş"
    sinyali olarak okur."""
    if round_no < 1:
        return None
    url = _PUBLIC_URL.format(round_no=round_no)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.get(url)
        if resp.status_code in (400, 404):
            return None
        resp.raise_for_status()
        return bytes.fromhex(resp.json()["randomness"])
    except Exception:
        return None
