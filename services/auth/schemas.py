"""
Auth istek/yanıt modelleri (pydantic).

FastAPI bu modellerle gelen JSON'u otomatik doğrular: geçersiz e-posta, kısa
şifre, yanlış rol veya 6 haneli olmayan kod gelirse endpoint'e girmeden 422 döner.
"""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


# ---- İstekler --------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr                                      # geçerli e-posta formatı zorunlu
    password: str = Field(min_length=6, max_length=128)  # en az 6 karakter
    role: Literal["user", "business"] = "user"           # sadece bu iki rol; varsayılan user


class VerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")                # tam 6 rakam


class ResendRequest(BaseModel):
    email: EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


# ---- Yanıtlar --------------------------------------------------------------

class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    """login yanıtı: hem access hem refresh token."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class AccessTokenResponse(BaseModel):
    """refresh yanıtı: sadece yeni access token."""
    access_token: str
    token_type: str = "bearer"


class InternalCredentialResponse(BaseModel):
    """Servisler-arası (internal) kimlik bilgisi — Mail Worker sub_id→email için kullanır.
    DIŞARIYA açılan bir uç değildir (bkz. routers/internal.py)."""
    id: str
    email: EmailStr
    role: str
