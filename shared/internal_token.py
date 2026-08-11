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

HEADER_NAME = "X-Internal-Token"


def internal_headers() -> dict[str, str]:
    """Internal uçlara giden isteklere eklenecek başlık.

    Token tanımlı değilse BOŞ sözlük döner — çağrı token'sız gider ve karşı taraf
    reddeder. Sessizce "token yokmuş gibi davranıp" geçmek yerine, isteğin açıkça
    başarısız olması istenir (fail-closed).
    """
    token = BaseConfig.internal_token
    return {HEADER_NAME: token} if token else {}
