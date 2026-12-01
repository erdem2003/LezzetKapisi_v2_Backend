
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from jose import jwt, JWTError
from shared.config import BaseConfig

def create_access_token(user_id: str, role: str, settings: BaseConfig,
                        isletme_id: str | None = None, sifre_degismeli: bool = False) -> str:
    """Faz 10: çalışan token'ı `biz` (bağlı işletme) ve gerekirse `sd` (önce şifreni
    değiştir) taşır. İşletme servisi yetkiyi bunlardan + kendi `calisanlar` tablosundan
    kurar; her istekte auth'a sormaz."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_ttl_min)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "exp": expire,
    }
    if isletme_id:
        payload["biz"] = str(isletme_id)
    if sifre_degismeli:
        payload["sd"] = True
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)



def create_refresh_token(user_id: str, role: str, settings: BaseConfig, *,
                         jti: str | None = None, expire: datetime | None = None) -> str:
    """Uzun ömürlü refresh token.

    `jti` (rastgele kimlik) ROTASYON İÇİN ŞART (C4): payload'ın geri kalanı (sub, role,
    type, exp) aynı saniye içinde birebir aynı olur ve jti olmasaydı iki token AYNI
    string çıkardı. O zaman "eskisini iptal et, yenisini bas" işlemi kendi yeni
    token'ını iptal ederdi — kullanıcı anında dışarı düşerdi.

    `jti` / `expire` verilirse token DETERMİNİSTİKTİR (payload'da iat yok): rotasyon,
    kaybolan bir yanıtın tekrarına AYNI token'ı yeniden üretebilsin diye (test raporu
    2026-11-24 #20). Verilmezse eskisi gibi rastgele jti + şimdi+TTL.
    """
    if expire is None:
        expire = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_ttl_days)
    payload = {
        "sub": str(user_id),
        "role": str(role),
        "type": "refresh",
        "jti": jti or uuid4().hex,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: BaseConfig) -> dict | None:
    try:

        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "access":
            return None
        return {"user_id": payload["sub"], "role": payload["role"],
                "isletme_id": payload.get("biz"), "sifre_degismeli": bool(payload.get("sd"))}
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
