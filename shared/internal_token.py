"""
Internal token — SAF kısım (FastAPI gerektirmez).

NEDEN AYRI DOSYA:
  `internal_auth.py` bir FastAPI dependency'si içeriyor ve bu yüzden modül
  seviyesinde `fastapi` import ediyor. Worker'lar HTTP SUNUCUSU DEĞİLDİR; onların
  ihtiyacı yalnızca "isteğe token başlığını ekle" tarafı. Tek dosya olsaydı üç
  worker imajı da fastapi + starlette + pydantic kurmak zorunda kalırdı.

  Bu ayrım Docker'a geçerken ortaya çıktı: mail worker konteyneri
  `ModuleNotFoundError: No module named 'fastapi'` ile açılmadı.

ÇAĞIRAN TARAF burayı kullanır (worker'lar, servisler-arası HTTP çağrıları).
DOĞRULAYAN TARAF `internal_auth.require_internal_token`'ı kullanır (FastAPI uçları).
"""

from shared.config import BaseConfig
from shared.logging_setup import trace_headers

HEADER_NAME = "X-Internal-Token"


def internal_headers() -> dict[str, str]:
    """Internal uçlara giden isteklere eklenecek başlıklar (token + iz sürme).

    Token tanımlı değilse token BAŞLIĞI konmaz — çağrı token'sız gider ve karşı taraf
    reddeder. Sessizce "token yokmuş gibi davranıp" geçmek yerine, isteğin açıkça
    başarısız olması istenir (fail-closed).

    F4: X-Request-Id de buraya eklenir. Servisler-arası çağrıların TAMAMI bu fonksiyondan
    geçtiği için, iz sürme başlığını tek yerde eklemek 5 çağrı yerini de kapsar — birini
    unutma ihtimali kalmaz.
    """
    token = BaseConfig.internal_token
    basliklar = {HEADER_NAME: token} if token else {}
    basliklar.update(trace_headers())
    return basliklar
