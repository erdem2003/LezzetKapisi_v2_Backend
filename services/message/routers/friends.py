"""
Arkadaşlık uçları — /message-api/friends/*

Yetki modeli: hepsi `require_role("user")`. İşletme hesabının arkadaşı olmaz;
işletme yalnızca kendisine açılan sohbetlere cevap verir (F3).

Kimlik gövdeden alınmaz: gönderen daima token'ın `sub` değeridir.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared import event_bus
from shared.auth_dep import CurrentUser, require_role
from shared.internal_auth import require_internal_token
from shared.ratelimit import rate_limit

from services.message import user_client
from services.message.db import get_pool
from services.message.repository import friends_repo as fr
from services.message.routers import ws as gercek_zamanli
from services.message.schemas import (
    FriendOut,
    FriendRequestCreate,
    FriendRequestOut,
    FriendshipDurumOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/message-api", tags=["arkadaslik"])

# Hesap başına istek sınırı: arkadaşlık isteği spam'e en açık yazma yolu.
# Sessiz filtre tacizi alıcı tarafında keser, bu sınır kaynakta keser.
ISTEK_LIMITI = rate_limit("friend_request", limit=30, window_s=3600, role="user")


@router.get("/friends", response_model=list[FriendOut])
async def arkadaslarim(user: CurrentUser = Depends(require_role("user"))):
    """Arkadaş listesi (yalnız id + tarih; isim/foto user servisinden çözülür)."""
    rows = await fr.arkadas_listesi(get_pool(), UUID(user.user_id))
    return [dict(r) for r in rows]


@router.get("/friends/requests", response_model=list[FriendRequestOut])
async def istekler(
    yon: str = Query("gelen", pattern="^(gelen|giden)$"),
    user: CurrentUser = Depends(require_role("user")),
):
    """Bekleyen istekler. `yon=gelen` sessiz filtreden geçmiş olanları gösterir."""
    pool = get_pool()
    uid = UUID(user.user_id)
    rows = await (fr.gelen_istekler(pool, uid) if yon == "gelen" else fr.giden_istekler(pool, uid))
    return [dict(r) for r in rows]


@router.get("/friends/durum/{other_id}", response_model=FriendshipDurumOut)
async def iliski_durumu(other_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """Profil ekranındaki düğme ne yazsın? (yok | istek_gonderildi | istek_geldi | arkadas | kendisi)"""
    durum, request_id = await fr.durum(get_pool(), UUID(user.user_id), other_id)
    return {"durum": durum, "request_id": request_id}


@router.post("/friends/requests", status_code=201, response_model=FriendRequestOut)
async def istek_gonder(
    body: FriendRequestCreate,
    user: CurrentUser = Depends(ISTEK_LIMITI),
):
    """Arkadaşlık isteği gönder.

    SESSİZ FİLTRE burada bilerek KONTROL EDİLMEZ: karşı taraf seni süzmüşse istek
    yine 201 döner ve veritabanına yazılır — sadece onun listesinde görünmez.
    Burada 403 dönmek "seni süzdüler" bilgisini sızdırırdı.
    """
    pool = get_pool()
    gonderen = UUID(user.user_id)
    if gonderen == body.to_user:
        raise HTTPException(status_code=422, detail="Kendine arkadaşlık isteği gönderemezsin.")
    if await fr.arkadas_mi(pool, gonderen, body.to_user):
        raise HTTPException(status_code=409, detail="Zaten arkadaşsınız.")

    # Karşı taraf sana zaten istek göndermişse, ikinci bir istek yerine ONU kabul et:
    # iki kişi aynı anda istek gönderince "iki bekleyen istek" tuhaflığı oluşmasın.
    karsi = await fr.bekleyen_istek(pool, body.to_user, gonderen)
    if karsi is not None:
        row = await fr.istek_kabul(pool, karsi["request_id"], gonderen)
        if row is not None:
            await _yayinla(event_bus.EVENT_PUSH_FRIEND_ACCEPTED, row["from_user"], gonderen)
            return dict(row)

    row = await fr.istek_olustur(pool, gonderen, body.to_user)
    if row is None:
        raise HTTPException(status_code=409, detail="Bu kişiye zaten bekleyen bir isteğin var.")

    await _yayinla(event_bus.EVENT_PUSH_FRIEND_REQUEST, body.to_user, gonderen)
    return dict(row)


@router.post("/friends/requests/{request_id}/accept", response_model=FriendRequestOut)
async def istek_kabul_et(request_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """İsteği kabul et — arkadaşlık aynı transaction'da kurulur."""
    row = await fr.istek_kabul(get_pool(), request_id, UUID(user.user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Bekleyen böyle bir istek yok.")
    await _yayinla(event_bus.EVENT_PUSH_FRIEND_ACCEPTED, row["from_user"], UUID(user.user_id))
    return dict(row)


@router.post("/friends/requests/{request_id}/reject", status_code=204)
async def istek_reddet(request_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """İsteği reddet. Karşı tarafa bildirim GİTMEZ — reddedildiğini öğrenmesi gerekmiyor."""
    if not await fr.istek_reddet(get_pool(), request_id, UUID(user.user_id)):
        raise HTTPException(status_code=404, detail="Bekleyen böyle bir istek yok.")


@router.delete("/friends/requests/{request_id}", status_code=204)
async def istek_geri_cek(request_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """Gönderen kendi isteğini geri çeker."""
    if not await fr.istek_iptal(get_pool(), request_id, UUID(user.user_id)):
        raise HTTPException(status_code=404, detail="Geri çekilecek bekleyen bir istek yok.")


@router.delete("/friends/{other_id}", status_code=204)
async def arkadasliktan_cikar(other_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """Arkadaşlıktan çıkar.

    Aynı anda karşı taraf SESSİZ FİLTREYE alınır: yeniden istek gönderebilir ama
    listende görünmez. Kullanıcılar arası "engelleme" bilinçli olarak yok —
    engellendiğini kimse öğrenmez (bkz. friends_repo modül başlığı).
    """
    if not await fr.arkadasliktan_cikar(get_pool(), UUID(user.user_id), other_id):
        raise HTTPException(status_code=404, detail="Bu kişiyle arkadaş değilsin.")


@router.delete("/friends/filtre/{other_id}", status_code=204)
async def sessiz_filtreyi_kaldir(other_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    """Sessiz filtreyi kaldır: o kişinin istekleri yeniden görünür olsun."""
    if not await fr.sessiz_filtreyi_kaldir(get_pool(), UUID(user.user_id), other_id):
        raise HTTPException(status_code=404, detail="Bu kişi filtrelenmiş değil.")


# ---------------------------------------------------------------------------
# internal — arkadaş id listesi (SERVİSLER-ARASI; gateway dışarı açmaz)
# ---------------------------------------------------------------------------
@router.get("/internal/friends/{user_id}", dependencies=[Depends(require_internal_token)])
async def internal_arkadas_idleri(user_id: UUID) -> dict:
    """İÇ UÇ — Business servisi "arkadaşlarının puanı" için çağırır.

    Yıldızlar business_db'de, arkadaşlık burada: cross-DB JOIN yerine id listesi
    taşınır (menu-service'in business id listesi taşıma deseninin aynısı)."""
    ids = await fr.arkadas_idleri(get_pool(), user_id)
    return {"user_id": str(user_id), "friend_ids": [str(i) for i in ids]}


async def _arkadaslik_olayi(olay: str, hedef_user_id, kaynak_user_id) -> dict:
    """Push olayı. Başlık/gövde kullanıcı adıyla ("burak_mesaj sana arkadaşlık isteği
    gönderdi"); ad çözülemezse worker şablonu kullanılır."""
    alanlar = {"type": olay, "recipient_id": str(hedef_user_id),
               "from_user_id": str(kaynak_user_id)}
    ad = await user_client.kullanici_adi(kaynak_user_id)
    if ad:
        if olay == event_bus.EVENT_PUSH_FRIEND_REQUEST:
            alanlar["title"] = "Arkadaşlık isteği"
            alanlar["body"] = f"{ad} sana arkadaşlık isteği gönderdi."
        elif olay == event_bus.EVENT_PUSH_FRIEND_ACCEPTED:
            alanlar["title"] = "İstek kabul edildi"
            alanlar["body"] = f"{ad} arkadaşlık isteğini kabul etti."
    return alanlar


async def _yayinla(olay: str, hedef_user_id, kaynak_user_id) -> None:
    """Push bildirimi yayını — BEST EFFORT.

    Kuyruk yazılamazsa arkadaşlık işlemi yine tamamdır: bildirim, işlemin kendisi
    değil sonucudur. (Doğrulama kodu/hesap silme gibi 503 dönen akışlardan farkı bu.)
    """
    # Anlık duyuru: karşı taraf uygulamadaysa istek listesi kendiliğinden tazelensin.
    try:
        await gercek_zamanli.yayinla(
            str(hedef_user_id),
            {"type": olay.split(".")[-1], "from_id": str(kaynak_user_id)},
        )
    except Exception as e:
        logger.warning("Anlik duyuru gonderilemedi: %s", e)

    try:
        await event_bus.publish(
            event_bus.STREAM_PUSH,
            # Alan adları push_worker'ın beklediği sözleşme: type + recipient_id.
            # `from_user_id` data'ya düşer; mobil bildirime dokununca o profili açar.
            await _arkadaslik_olayi(olay, hedef_user_id, kaynak_user_id),
        )
    except Exception as e:
        logger.warning("Bildirim kuyruga birakilamadi (islem yine de tamam): %s", e)
