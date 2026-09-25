"""
Business servisine tek soruluk istemci: "bu işletmeye mesaj yazılabilir mi?"

NEDEN HTTP: ayar business_db'de (işletme profilinin parçası), sohbet message_db'de.
Cross-DB JOIN yasak; iki seçenekten (mobil iki ucu ayrı çağırsın / servis internal
ucu çağırsın) burada İKİNCİSİ seçildi, çünkü kural sunucuda zorlanmalı — mobilin
"kapalıymış" demesine güvenip yazmaya izin vermek kuralı istemciye devretmek olurdu.

BAĞIMLILIK BİLİNÇLİ: business servisi düşerse yeni işletme sohbeti açılamaz
(503 döner). Var olan sohbetler ve kullanıcılar arası mesajlaşma ETKİLENMEZ —
bu yüzden kontrol yalnızca sohbet açma/mesaj gönderme yolunda, listelemede değil.
"""

import logging
from uuid import UUID

import httpx

from shared import cache
from shared.internal_token import internal_headers

from services.message.config import settings

logger = logging.getLogger(__name__)


class BusinessErisilemiyor(RuntimeError):
    """Business servisi cevap vermedi — çağıran 503'e çevirir."""


def _anahtar(business_id: str) -> str:
    return f"message:business-setting:{business_id}"


async def mesajlasma_ayari(business_id: UUID) -> dict:
    """{business_id, messaging_enabled, business_name} — kısa ömürlü önbellekli.

    Önbellek best-effort: Redis yoksa her seferinde business'a sorulur (yavaşlar,
    çalışmaya devam eder). TTL kısa (varsayılan 60 sn) çünkü işletme mesajlaşmayı
    kapattığında kullanıcı bunu dakikalar sonra değil saniyeler sonra görmeli.
    """
    anahtar = _anahtar(str(business_id))
    onbellek = await cache.get_json(anahtar)
    if onbellek is not None:
        return onbellek

    url = f"{settings.business_service_url}/business-api/internal/businesses/{business_id}/messaging"
    try:
        async with httpx.AsyncClient(timeout=4) as c:
            r = await c.get(url, headers=internal_headers())
    except Exception as e:
        logger.warning("Isletme mesajlasma ayari alinamadi: %s", e)
        raise BusinessErisilemiyor(str(e)) from e

    if r.status_code == 404:
        return {"business_id": str(business_id), "messaging_enabled": False, "bulunamadi": True}
    if r.status_code != 200:
        logger.warning("Isletme ayari beklenmeyen yanit: %s", r.status_code)
        raise BusinessErisilemiyor(f"HTTP {r.status_code}")

    veri = r.json()
    await cache.set_json(anahtar, veri, ttl=settings.business_setting_ttl)
    return veri
