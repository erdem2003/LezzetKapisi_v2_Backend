"""
Message servisine tek soruluk istemci: "bu kullanıcının arkadaşları kimler?"

NEDEN HTTP: arkadaşlık message_db'de, yıldızlar business_db'de. Cross-DB JOIN yasak,
bu yüzden ID LİSTESİ TAŞINIR (menu-service'in business id listesi taşıma deseninin
aynısı): message servisi id'leri verir, business servisi kendi tablosunda sorgular.

FAIL-SOFT: message servisi erişilemezse "arkadaş yok" sayılır — işletme sayfası
arkadaş rozeti olmadan açılmaya devam eder. Sosyal katman bir süstür; onun yüzünden
ana ekranın 503 dönmesi kabul edilemez. (user servisinin istatistik toplayıcısında
verilen kararın aynısı.)
"""

import logging
from uuid import UUID

import httpx

from shared.internal_token import internal_headers

from services.business.config import settings

logger = logging.getLogger(__name__)


async def arkadas_idleri(user_id: UUID) -> list[UUID]:
    """Kullanıcının arkadaşlarının id'leri. Hata hâlinde BOŞ liste."""
    url = f"{settings.message_service_url}/message-api/internal/friends/{user_id}"
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(url, headers=internal_headers())
            r.raise_for_status()
            return [UUID(x) for x in r.json().get("friend_ids", [])]
    except Exception as e:
        logger.warning("Arkadas listesi alinamadi (sosyal rozet gosterilmeyecek): %s", e)
        return []


async def mesajlasma_durumu_bildir(business_id: UUID, enabled: bool) -> None:
    """İşletme mesajlaşmayı açtı/kapattı → message servisi açık sohbetlere canlı yayar.

    FAIL-SOFT: yayın bir kolaylıktır; message servisi erişilemezse ayar yine kaydedilmiş
    sayılır (kullanıcı ekranı açılışta ya da gönderme denemesinde zaten doğru durumu görür)."""
    url = f"{settings.message_service_url}/message-api/internal/businesses/{business_id}/messaging"
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.post(url, params={"enabled": str(enabled).lower()}, headers=internal_headers())
            r.raise_for_status()
    except Exception as e:
        logger.warning("Mesajlasma durumu yayilamadi (ayar kaydedildi): %s", e)
