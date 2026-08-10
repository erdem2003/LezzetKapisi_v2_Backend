"""
Ortak JWT doğrulama — FastAPI dependency'leri (servisler-arası paylaşılır).

shared/jwt_utils.decode_access_token imzayı + süreyi + type'ı kontrol eder; buradaki
get_current_user onu FastAPI'ye bağlar ve Authorization header'ını okur. JWT ayarları
BaseConfig'te (jwt_secret/jwt_algorithm) — sınıf niteliği olarak doğrudan okunur.

İki katman (kimlik ≠ yetki):
  - get_current_user → token geçerli mi? (401 değilse)
  - require_role      → rol uygun mu?      (403 değilse)

Not: Business servisi kendi deps.py'sini kullanıyor (daha önce yazılmıştı); yeni
servisler (Media, User...) buradan alır. İleride Business de buraya bağlanabilir.
"""

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

from shared.config import BaseConfig
from shared.jwt_utils import decode_access_token


@dataclass
class CurrentUser:
    user_id: str   # token 'sub' = credentials.id (= business_id / user_id)
    role: str      # "user" | "business"


async def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    """Authorization: Bearer <access_token> başlığını doğrular, kimliği döner. Aksi halde 401."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Yetkilendirme başlığı eksik veya hatalı.")

    token = authorization[len("Bearer "):].strip()
    payload = decode_access_token(token, BaseConfig)   # {"user_id":..., "role":...} veya None
    if payload is None:
        raise HTTPException(status_code=401, detail="Geçersiz veya süresi dolmuş token.")

    return CurrentUser(user_id=payload["user_id"], role=payload["role"])


def require_role(role: str):
    """Belirli bir rolü zorunlu kılan dependency üretir. Rol uymazsa 403."""
    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role != role:
            raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok.")
        return user

    return checker
