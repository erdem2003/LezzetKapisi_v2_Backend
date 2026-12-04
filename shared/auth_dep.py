"""
Ortak JWT doğrulama — FastAPI dependency'leri (servisler-arası paylaşılır).

shared/jwt_utils.decode_access_token imzayı + süreyi + type'ı kontrol eder; buradaki
get_current_user onu FastAPI'ye bağlar ve Authorization header'ını okur. JWT ayarları
BaseConfig'te (jwt_secret/jwt_algorithm) — sınıf niteliği olarak doğrudan okunur.

İki katman (kimlik ≠ yetki):
  - get_current_user → token geçerli mi? (401 değilse)
  - require_role      → rol uygun mu?      (403 değilse)

D1'den sonra TÜM servisler buradan alıyor — Business'ın kendi kopyası (deps.py) silindi.
"""

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

from shared.config import BaseConfig
from shared.jwt_utils import decode_access_token


@dataclass
class CurrentUser:
    user_id: str   # token 'sub' = credentials.id (= business_id / user_id)
    role: str      # "user" | "business" | "admin" | "employee"
    # Faz 10: işletme sahibinde kendi id'si, çalışanda bağlı olduğu işletme; diğerlerinde None.
    isletme_id: str | None = None
    sifre_degismeli: bool = False   # yalnız çalışan, ilk girişte


async def get_current_user(authorization: str | None = Header(default=None)) -> CurrentUser:
    """Authorization: Bearer <access_token> başlığını doğrular, kimliği döner. Aksi halde 401."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Yetkilendirme başlığı eksik veya hatalı.")

    token = authorization[len("Bearer "):].strip()
    payload = decode_access_token(token, BaseConfig)   # {"user_id":..., "role":...} veya None
    if payload is None:
        raise HTTPException(status_code=401, detail="Geçersiz veya süresi dolmuş token.")

    # Faz 9 — askıya alınmış hesap, elindeki henüz süresi dolmamış token'la da giremez.
    # media ve yolo imajlarında redis paketi yok ve kuyruk bağlantısı açmıyorlar: import
    # patlarsa askida_mi'nin kendi FAIL-OPEN kuralı uygulanır (istemci yok → askıda değil).
    try:
        from shared import event_bus
    except ImportError:
        event_bus = None
    if event_bus is not None and await event_bus.askida_mi(payload["user_id"]):
        # Başlık: istemci bu 403'ü "yetkin yok"tan ayırıp oturumu kapatabilsin.
        raise HTTPException(status_code=403, detail="Hesabın askıya alındı.",
                            headers={"X-Hesap-Askida": "1"})
    isletme_id = payload.get("isletme_id")
    if payload["role"] == "business":
        isletme_id = payload["user_id"]
    return CurrentUser(user_id=payload["user_id"], role=payload["role"],
                       isletme_id=isletme_id, sifre_degismeli=payload.get("sifre_degismeli", False))


# Misafir (2026-12-04) — giriş yapmadan göz atan kullanıcı.
# Kimliği "sıfır UUID": hiçbir kayıtla eşleşmez, yani "benim oyum/favorim/katıldım mı"
# sorguları doğal olarak boş/false döner. Rolü "guest": require_role(...) her zaman reddeder.
MISAFIR_ID = "00000000-0000-0000-0000-000000000000"


async def get_okuyucu(authorization: str | None = Header(default=None)) -> CurrentUser:
    """YALNIZ OKUMA uçları için: başlık YOKSA misafir döner; başlık VARSA get_current_user ile
    aynı kural (geçersiz/süresi dolmuş token yine 401 — mobil yenileme akışı bozulmasın).
    Yazma uçlarında KULLANILMAZ: orada get_current_user / require_role kalır."""
    if not authorization:
        return CurrentUser(user_id=MISAFIR_ID, role="guest")
    return await get_current_user(authorization)


def require_role(role: str):
    """Belirli bir rolü zorunlu kılan dependency üretir. Rol uymazsa 403."""
    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role != role:
            raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok.")
        return user

    return checker


def require_roles(*roller: str):
    """require_role'un çoklu hâli (Faz 10: işletme sahibi VEYA çalışanı)."""
    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roller:
            raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok.")
        return user

    return checker
