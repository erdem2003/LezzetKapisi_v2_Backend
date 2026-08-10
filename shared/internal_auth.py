"""
Servisler-arası (internal) uç koruması — paylaşılan token.

NE İŞE YARAR: internal/* uçları worker'ların çağırdığı uçlardır; çağıran bir
KULLANICI olmadığı için JWT konulamaz (worker'ın hesabı/şifresi yok). Bunun
yerine backend bileşenlerinin ortak bildiği bir sır kullanılır.

  Çağıran (worker/servis) : headers=internal_headers()  → X-Internal-Token: <sır>
  Çağrılan (uç)           : Depends(require_internal_token) → eşleşmezse 403

Gateway zaten /*/internal/* yollarını dışarıya kapatıyor (gateway/nginx.conf).
Bu modül İKİNCİ katman: gateway'i baypas edebilen (ör. cluster içindeki başka bir
pod) için de kapıyı kapatır. Tek katmana güvenilmez — nginx'te bir path kuralı
yanlış yazılırsa bu token yine tutar.

Sır nereden gelir: INTERNAL_TOKEN env değişkeni (K8s Secret / .env). Repoya yazılmaz.
"""

import secrets

from fastapi import Header, HTTPException

from shared.config import BaseConfig

HEADER_NAME = "X-Internal-Token"


async def require_internal_token(
    x_internal_token: str | None = Header(default=None),
) -> None:
    """internal/* uçlarına FastAPI dependency olarak takılır. Token yoksa/yanlışsa 403.

    Yapılandırma eksikse (INTERNAL_TOKEN boş) 503 döner — yani AÇIK BIRAKMAZ.
    Sır tanımlanmadığı için herkesi içeri almak, korumayı sessizce kaldırmak olurdu;
    fail-closed davranış tercih edildi.
    """
    expected = BaseConfig.internal_token
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="INTERNAL_TOKEN yapılandırılmamış; internal uçlar kapalı.",
        )

    # compare_digest: sabit süreli karşılaştırma. Normal '==' karakter karakter kıyaslayıp
    # ilk farkta durur; aradaki süre farkından token harf harf tahmin edilebilir (timing attack).
    if not x_internal_token or not secrets.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=403, detail="Geçersiz internal token.")


def internal_headers() -> dict[str, str]:
    """Çağıran taraf (worker / servis) için hazır başlık sözlüğü.

    Başlık adı tek yerde tanımlı olsun diye fonksiyon: adı değiştirmek gerekirse
    çağıran 4 dosyayı tek tek düzeltmek yerine burası değişir.
    """
    token = BaseConfig.internal_token
    return {HEADER_NAME: token} if token else {}
