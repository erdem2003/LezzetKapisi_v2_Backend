
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from jose import jwt, JWTError
from shared.config import BaseConfig

def create_access_token(user_id: str, role: str, settings: BaseConfig) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_ttl_min)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)



def create_refresh_token(user_id: str, role: str, settings: BaseConfig) -> str:
    """Uzun ömürlü refresh token.

    `jti` (rastgele kimlik) ROTASYON İÇİN ŞART (C4): payload'ın geri kalanı (sub, role,
    type, exp) aynı saniye içinde birebir aynı olur ve jti olmasaydı iki token AYNI
    string çıkardı. O zaman "eskisini iptal et, yenisini bas" işlemi kendi yeni
    token'ını iptal ederdi — kullanıcı anında dışarı düşerdi.
    """
    expire = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_ttl_days)
    payload = {
        "sub": str(user_id),
        "role": str(role),
        "type": "refresh",
        "jti": uuid4().hex,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: BaseConfig) -> dict | None:
    try:

        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "access":
            return None
        return {"user_id": payload["sub"], "role": payload["role"]}
    except JWTError:
        return None


def decode_refresh_token(token: str, settings: BaseConfig) -> str | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "refresh":
            return None
        return payload["sub"]
    except JWTError:
        return None
