"""
User servisine tek soruluk istemci: "bu kullanıcının görünen adı ne?"

NEDEN: push bildiriminin başlığı "burak_mesaj" olmalı, "Yeni mesaj" değil. Kullanıcı adı
user_db'de; message servisi oraya bakamaz (database-per-service). Mevcut internal
`/user-api/internal/users/batch` ucu kullanılır — yeni uç açılmadı.

BEST EFFORT: user servisi cevap vermezse None döner, bildirim şablon başlıkla ("Yeni mesaj")
gider. Bildirim yüzünden mesaj gönderimi asla başarısız olmaz.
"""

import logging
from uuid import UUID

import httpx

from shared import cache
from shared.internal_token import internal_headers

from services.message.config import settings

logger = logging.getLogger(__name__)

# Kullanıcı adı nadiren değişir; her mesajda user servisine gitmemek için önbellek.
_TTL = 600


def _anahtar(user_id: str) -> str:
    return f"message:username:{user_id}"


async def kullanici_adi(user_id: UUID) -> str | None:
    anahtar = _anahtar(str(user_id))
    onbellek = await cache.get_json(anahtar)
    if onbellek is not None:
        return onbellek.get("username")

    url = f"{settings.user_service_url}/user-api/internal/users/batch"
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(url, params={"ids": str(user_id)}, headers=internal_headers())
        if r.status_code != 200:
            logger.warning("Kullanici adi alinamadi: HTTP %s", r.status_code)
            return None
        satirlar = r.json()
    except Exception as e:
        logger.warning("Kullanici adi alinamadi: %s", e)
        return None

    if not satirlar:
        return None
    ad = satirlar[0].get("username")
    await cache.set_json(anahtar, {"username": ad}, ttl=_TTL)
    return ad
