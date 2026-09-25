"""
WebSocket ucu — /message-api/ws

Sözleşme (mobil bunu bilir):
  • Bağlanma: JWT `Sec-WebSocket-Protocol: bearer, <token>` başlığında gelir.
    Query string'e TOKEN YAZILMAZ: URL'ler proxy ve erişim loglarına düşer.
  • Sunucudan gelen olaylar: {"type": "message.new"|"message.read"|"typing"|
    "friend.request"|"friend.accepted", ...}
  • İstemciden gelenler: {"type": "typing", "conversation_id": ..., "acik": true|false}
    ve {"type": "ping"} (canlı tutma).

KAYIPSIZLIK BU UÇTA DEĞİL: bağlantı koptuğunda hiçbir şey birikmez. İstemci
yeniden bağlanınca `GET /conversations/{id}/messages?after=<son_gördüğüm>` ile farkı
çeker. Bu yüzden WebSocket'in düşmesi veri kaybı değil, yalnızca gecikme demektir.
"""

import logging
from uuid import UUID, uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from shared.config import BaseConfig
from shared.jwt_utils import decode_access_token

from services.message.db import get_pool
from services.message.realtime import pubsub
from services.message.realtime.manager import manager
from services.message.repository import chat_repo as cr

logger = logging.getLogger(__name__)

# Bu SÜRECİN kimliği. Pub/Sub'a bıraktığımız duyuruya damga olarak konur; geri
# geldiğinde kendi yayınımızı tanıyıp ikinci kez teslim etmeyiz.
SUREC_ID = uuid4().hex

router = APIRouter(prefix="/message-api", tags=["gercek-zamanli"])


def _token_cikar(ws: WebSocket) -> str | None:
    """Token'ı alt protokol başlığından okur: "bearer, <token>"."""
    ham = ws.headers.get("sec-websocket-protocol")
    if not ham:
        return None
    parcalar = [p.strip() for p in ham.split(",")]
    if len(parcalar) >= 2 and parcalar[0].lower() == "bearer":
        return parcalar[1]
    return None


@router.websocket("/ws")
async def websocket_ucu(ws: WebSocket):
    token = _token_cikar(ws)
    payload = decode_access_token(token, BaseConfig) if token else None
    if payload is None:
        # Politika ihlali kodu: el sıkışma tamamlanmadan kapatılır, sebep açıktır.
        await ws.close(code=1008, reason="Gecersiz veya eksik token")
        return

    kimlik = payload["user_id"]
    rol = payload["role"]
    # Kabul ederken alt protokolü geri vermek zorunludur; aksi hâlde tarayıcı/OkHttp
    # el sıkışmayı reddeder.
    await ws.accept(subprotocol="bearer")

    ilk = await manager.ekle(kimlik, ws)
    if ilk:
        await pubsub.abone_ol(kimlik)
    logger.info("WS baglandi: %s (rol=%s, surecteki baglanti=%d)",
                kimlik, rol, manager.baglanti_sayisi())

    try:
        while True:
            gelen = await ws.receive_json()
            await _istemci_olayi(kimlik, rol, gelen)
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.info("WS hatasi (%s): %s", kimlik, e)
    finally:
        son = await manager.cikar(kimlik, ws)
        if son:
            await pubsub.abonelikten_cik(kimlik)


async def _istemci_olayi(kimlik: str, rol: str, gelen: dict) -> None:
    """İstemciden gelen olaylar. MESAJ BURADAN GÖNDERİLMEZ.

    Mesaj yazma yolu REST'tir (POST .../messages): doğrulama, hız sınırı, engel
    kontrolü ve kalıcılık orada tek yerde duruyor. WebSocket üzerinden ikinci bir
    yazma yolu açmak, aynı kuralları iki yerde kopyalamak olurdu.
    """
    tur = gelen.get("type")
    if tur == "ping":
        return
    if tur != "typing":
        return

    conversation_id = gelen.get("conversation_id")
    if not conversation_id:
        return
    try:
        conv = await cr.sohbet_getir(get_pool(), UUID(str(conversation_id)))
    except ValueError:
        return
    if conv is None or not cr.katilimci_mi(conv, UUID(kimlik), rol):
        return      # tarafı değilsen "yazıyor" da gönderemezsin

    hedef = cr.karsi_taraf(conv, UUID(kimlik))
    await yayinla(
        str(hedef),
        {"type": "typing", "conversation_id": str(conversation_id),
         "from_id": kimlik, "acik": bool(gelen.get("acik", True))},
    )


async def yayinla(hedef_kimlik: str, veri: dict) -> int:
    """Olayı hedefe ulaştır: önce bu süreçteki soketler, sonra diğer replica'lar.

    Yerel teslim önce denenir çünkü tek replica'lı kurulumda (yerel geliştirme,
    Render ücretsiz plan) Redis hiç gerekmesin. Dönen sayı, bu SÜREÇTE yazılan
    soket adedidir — çağıran bunu "alıcı ekranda mı" sorusuna cevap olarak kullanır
    (bağlıysa push bildirimi gönderilmez).

    ÇİFT TESLİM TUZAĞI: duyuru yayınlandığında bu süreç de kendi abone olduğu
    kanaldan onu geri alır. `_kaynak` damgası sayesinde kendi yayınımızı ikinci kez
    teslim etmeyiz (bkz. teslim_et)."""
    yerel = await manager.gonder(hedef_kimlik, veri)
    # Aynı kullanıcı başka bir replica'da da bağlı olabilir (telefon + tablet):
    # yerel teslim yapılmış olsa bile duyuru yayınlanır.
    await pubsub.yayinla(hedef_kimlik, dict(veri, _kaynak=SUREC_ID))
    return yerel


async def teslim_et(kimlik: str, veri: dict) -> None:
    """Pub/Sub'dan gelen duyuruyu bu süreçteki soketlere yazar (pubsub.baslat'a verilir)."""
    if veri.pop("_kaynak", None) == SUREC_ID:
        return      # kendi yayınımız; yerelde zaten teslim edildi
    await manager.gonder(kimlik, veri)
