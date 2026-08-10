"""
JWT doğrulama — FastAPI dependency'leri (Business servisinin ilk korumalı katmanı).

Gateway henüz YOK; bu yüzden korumalı uçlar token'ı SERVİS İÇİNDE doğrular.
shared/jwt_utils.decode_access_token imzayı + süreyi + type'ı kontrol eder; buradaki
get_current_user onu FastAPI'ye bağlar ve Authorization header'ını okur.

İki katman (kimlik ≠ yetki):
  - Kimlik (authentication): token geçerli mi?           → get_current_user
  - Yetki (authorization):   rol/sahiplik uygun mu?       → require_role + uçtaki sub==owner kontrolü

Neden token'a güvenebiliriz: token'ı biz JWT_SECRET ile İMZALADIK. Kullanıcı payload'ı
(ör. role'ü user→business) değiştirirse imza tutmaz, decode başarısız olur → 401.

Not: Bu dependency'ler ileride birden çok servis için ortaklaşacaksa shared/'a taşınabilir;
şimdilik ilk kullanan servisin içinde (YAGNI).
"""

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

from shared.jwt_utils import decode_access_token
from services.business.config import settings


@dataclass
class CurrentUser:
    user_id: str   # token 'sub' = credentials.id = business_id
    role: str      # "user" | "business"


async def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    """Authorization: Bearer <access_token> başlığını doğrular, kimliği döner.

    Başlık yoksa/biçimsizse veya imza/süre geçersizse 401.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Yetkilendirme başlığı eksik veya hatalı.")

    token = authorization[len("Bearer "):].strip()
    payload = decode_access_token(token, settings)   # {"user_id":..., "role":...} veya None
    if payload is None:
        raise HTTPException(status_code=401, detail="Geçersiz veya süresi dolmuş token.")

    return CurrentUser(user_id=payload["user_id"], role=payload["role"])


def require_role(role: str):
    """Belirli bir rolü ZORUNLU kılan dependency üretir (ör. sadece 'business').

    Kullanım:
        user: CurrentUser = Depends(require_role("business"))
    Rol uymazsa 403. (Sahiplik — sub==owner — kontrolü uçta ayrıca yapılır.)
    """
    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role != role:
            raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok.")
        return user

    return checker
