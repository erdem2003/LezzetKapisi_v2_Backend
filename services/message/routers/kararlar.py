"""
Grup kararı uçları — /message-api/kararlar/* (Faz 12, hafiza/faz12.md)

"Nerede yesek?": kuran kişi arkadaşlarını ve 2–6 aday işletmeyi seçer; herkes "olur"
dediklerini işaretler (çoklu onay); en çok onay alan kazanır.

Neden message servisinde: arkadaşlık, birebir sohbet (davet kartı), gerçek zamanlı yayın
ve push zaten burada. İşletme bilgisi business'ın iç ucundan toplu gelir (cross-DB yok).

Sıra her yazmada aynı (conversations.py ile tutarlı): ÖNCE veritabanı, SONRA WebSocket
duyurusu ve push. Duyuru/push best-effort — kaybolursa kayıt yine PostgreSQL'dedir.

Kapanış üç yoldan gelir, üçü de `_kapat_ve_bildir`'e düşer (idempotent, FOR UPDATE):
kuran "Kapat" der · herkes oy verir · süre dolar (cekilis-worker `karar:zamanlayici`
ya da okumada tembel kapanma).
"""

import logging
from datetime import datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query

from shared import event_bus
from shared.auth_dep import CurrentUser, require_role
from shared.internal_auth import require_internal_token
from shared.ratelimit import rate_limit

from services.message import business_client, user_client
from services.message.db import get_pool
from services.message.repository import chat_repo as cr
from services.message.repository import friends_repo as fr
from services.message.repository import karar_repo as kr
from services.message.routers import ws as gercek_zamanli
from services.message.routers.conversations import _msg_json
from services.message.schemas import KararAdayCreate, KararCreate, KararOyUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/message-api", tags=["karar"])

# Kişi başına saatte 20 karar: davet her üyeye kart + push demek, spam kapısı olmasın.
KARAR_LIMITI = rate_limit("karar_create", limit=20, window_s=3600, role="user")


def _hata(e: kr.KararHata) -> HTTPException:
    return HTTPException(status_code=e.kod, detail=e.mesaj)


async def _ozetler(ids: list[UUID], zorunlu: bool = False) -> dict[str, dict]:
    """İşletme özetleri. zorunlu=False: business düşükse boş sözlük (ekran kimlikle açılır)."""
    try:
        return await business_client.karar_ozeti(ids)
    except business_client.BusinessErisilemiyor:
        if zorunlu:
            raise HTTPException(status_code=503, detail="İşletme bilgisine şu an ulaşılamıyor, birazdan tekrar dene.")
        return {}


def _puanlar(ozet: dict[str, dict]) -> dict[str, float | None]:
    return {k: v.get("display_star") for k, v in ozet.items()}


async def _duyur(uyeler: list[UUID], karar_id: UUID) -> None:
    """Karar ekranı açık olan herkes yeniden çeksin (içerik değil, yalnız sinyal)."""
    for u in uyeler:
        try:
            await gercek_zamanli.yayinla(str(u), {"type": "karar.guncel", "karar_id": str(karar_id)})
        except Exception as e:
            logger.warning("karar duyurusu gonderilemedi: %s", e)


async def _push(tur: str, alici: UUID, baslik: str, metin: str, karar_id: UUID) -> None:
    try:
        await event_bus.publish(event_bus.STREAM_PUSH, {
            "type": tur, "recipient_id": str(alici), "title": baslik, "body": metin,
            "karar_id": str(karar_id)})
    except Exception as e:
        logger.warning("karar bildirimi kuyruga birakilamadi: %s", e)


def _saat(zaman: datetime | None) -> str:
    if zaman is None:
        return ""
    return " · " + zaman.astimezone(ZoneInfo("Europe/Istanbul")).strftime("%H:%M")


async def _kapat_ve_bildir(karar_id: UUID) -> bool:
    """Açıksa kapatır, üyelere duyurur ve sonucu push'lar. Zaten kapalıysa False (no-op)."""
    pool = get_pool()
    aday_idler = [r["business_id"] for r in await pool.fetch(
        "SELECT business_id FROM karar_adaylar WHERE karar_id = $1", karar_id)]
    ozet = await _ozetler(aday_idler)
    sonuc = await kr.kapat(pool, karar_id, _puanlar(ozet))
    if sonuc is None:
        return False
    try:
        await event_bus.get_queue().zrem(event_bus.KARAR_ZAMANLAYICI_KEY, str(karar_id))
    except Exception:
        pass            # zamanlayıcı düşürülemezse worker'ın çağrısı no-op olur
    karar = await kr.karar_satiri(pool, karar_id)
    uyeler = await kr.uye_idleri(pool, karar_id)
    await _duyur(uyeler, karar_id)
    kazanan = ozet.get(str(sonuc["kazanan"])) if sonuc["kazanan"] else None
    metin = (f"Kazanan: {kazanan['business_name']}{_saat(karar['zaman'])}" if kazanan
             else "Oylama bitti, sonuca bak.")
    for u in uyeler:
        await _push(event_bus.EVENT_PUSH_KARAR_SONUC, u, karar["baslik"], metin, karar_id)
    return True


async def _suresi_gectiyse_kapat(karar: dict) -> bool:
    """Tembel kapanma — zamanlayıcının yedeği (worker durmuşsa sonuç yine çıkar)."""
    if karar["durum"] == "acik" and karar["bitis_at"] <= datetime.now(timezone.utc):
        return await _kapat_ve_bildir(karar["karar_id"])
    return False


async def _uye_karari(karar_id: UUID, ben: UUID) -> dict:
    """Kararı getirir; üye değilsen 404 (varlığı bile sızmasın — sohbetlerdeki kuralın aynısı)."""
    pool = get_pool()
    karar = await kr.karar_satiri(pool, karar_id)
    if karar is None or not await kr.uye_mi(pool, karar_id, ben):
        raise HTTPException(status_code=404, detail="Karar bulunamadı.")
    return karar


async def _ayrinti_json(karar_id: UUID, ben: UUID) -> dict:
    pool = get_pool()
    a = await kr.ayrinti(pool, karar_id, ben)
    ozet = await _ozetler([x["business_id"] for x in a["adaylar"]])
    for x in a["adaylar"]:
        x["ozet"] = ozet.get(str(x["business_id"]))
    kazanan = a["kazanan_business_id"]
    kazanan_onay = next((x["onay"] for x in a["adaylar"] if x["business_id"] == kazanan), 0)
    benim = next((u for u in a["uyeler"] if u["user_id"] == ben), None)
    return {
        **{k: a[k] for k in ("karar_id", "kuran_id", "baslik", "zaman", "bitis_at", "durum",
                             "kazanan_business_id", "created_at", "kapandi_at")},
        "ben_kuran": a["kuran_id"] == ben,
        "oy_verdim": bool(benim and benim["oy_verdi_at"]),
        "uyeler": [{"user_id": u["user_id"], "oy_verdi": u["oy_verdi_at"] is not None} for u in a["uyeler"]],
        "adaylar": a["adaylar"],
        "kazanan": ozet.get(str(kazanan)) if kazanan else None,
        # Rezervasyona köprü: kişi sayısı = kazanana "olur" diyenler (en az 2)
        "kazanan_onay": kazanan_onay,
        "aday_sinir": kr.ADAY_MAX,
    }


# ---------------------------------------------------------------------------
# Kullanıcı uçları
# ---------------------------------------------------------------------------
@router.post("/kararlar", status_code=201)
async def karar_kur(body: KararCreate, user: CurrentUser = Depends(KARAR_LIMITI)) -> dict:
    """Karar kur: davetlilere birebir sohbette karar kartı + push gider."""
    pool = get_pool()
    ben = UUID(user.user_id)
    davetliler = [u for u in dict.fromkeys(body.uye_idler) if u != ben]
    for u in davetliler:
        if not await fr.arkadas_mi(pool, ben, u):
            raise HTTPException(status_code=403, detail="Yalnızca arkadaşlarını davet edebilirsin.")
    ozet = await _ozetler(body.business_idler, zorunlu=True)
    if any(str(b) not in ozet for b in body.business_idler):
        raise HTTPException(status_code=422, detail="Adaylardan biri bulunamadı.")
    try:
        karar_id = await kr.olustur(pool, ben, kr.YeniKarar(
            baslik=body.baslik, sure_dk=body.sure_dk, uye_idler=davetliler,
            business_idler=body.business_idler, zaman=body.zaman))
    except kr.KararHata as e:
        raise _hata(e)
    karar = await kr.karar_satiri(pool, karar_id)

    try:
        await event_bus.get_queue().zadd(event_bus.KARAR_ZAMANLAYICI_KEY,
                                         {str(karar_id): karar["bitis_at"].timestamp()})
    except Exception as e:
        logger.warning("karar zamanlayicisi yazilamadi (tembel kapanma devrede): %s", e)

    kuran_adi = await user_client.kullanici_adi(ben)
    for u in davetliler:
        try:
            conv = await cr.dm_getir_veya_ac(pool, ben, u)
            row = await cr.mesaj_yaz(pool, conv["conversation_id"], ben, "user", karar["baslik"],
                                     kind="karar_card", ref_id=karar_id)
            for alici in (u, ben):
                await gercek_zamanli.yayinla(str(alici), {"type": "message.new", "message": _msg_json(row)})
        except Exception as e:
            logger.warning("karar karti sohbete dusurulemedi: %s", e)
        await _push(event_bus.EVENT_PUSH_KARAR_DAVET, u, kuran_adi or "Nerede yesek?",
                    f"{karar['baslik']} — {len(set(body.business_idler))} aday, oyunu ver", karar_id)
    return await _ayrinti_json(karar_id, ben)


@router.get("/kararlar")
async def kararlarim(user: CurrentUser = Depends(require_role("user"))) -> list[dict]:
    """Açık kararlar önce, sonra son kapananlar. Kazananın adı özetten gelir."""
    pool = get_pool()
    ben = UUID(user.user_id)
    rows = await kr.kararlarim(pool, ben)
    kapanan = [await _suresi_gectiyse_kapat(r) for r in rows]
    if any(kapanan):
        rows = await kr.kararlarim(pool, ben)
    ozet = await _ozetler([r["kazanan_business_id"] for r in rows if r["kazanan_business_id"]])
    for r in rows:
        k = ozet.get(str(r["kazanan_business_id"])) if r["kazanan_business_id"] else None
        r["kazanan_adi"] = k["business_name"] if k else None
        r["oy_verdim"] = bool(r["oy_verdim"])
    return rows


@router.get("/kararlar/{karar_id}")
async def karar_getir(karar_id: UUID, user: CurrentUser = Depends(require_role("user"))) -> dict:
    ben = UUID(user.user_id)
    karar = await _uye_karari(karar_id, ben)
    await _suresi_gectiyse_kapat(karar)
    return await _ayrinti_json(karar_id, ben)


@router.post("/kararlar/{karar_id}/adaylar", status_code=201)
async def aday_ekle(karar_id: UUID, body: KararAdayCreate,
                    user: CurrentUser = Depends(require_role("user"))) -> dict:
    """Üye olan herkes aday ekleyebilir (en fazla 6)."""
    ben = UUID(user.user_id)
    await _uye_karari(karar_id, ben)
    ozet = await _ozetler([body.business_id], zorunlu=True)
    if str(body.business_id) not in ozet:
        raise HTTPException(status_code=422, detail="İşletme bulunamadı.")
    try:
        await kr.aday_ekle(get_pool(), karar_id, ben, body.business_id)
    except kr.KararHata as e:
        raise _hata(e)
    await _duyur(await kr.uye_idleri(get_pool(), karar_id), karar_id)
    return await _ayrinti_json(karar_id, ben)


@router.put("/kararlar/{karar_id}/oylarim")
async def oyla(karar_id: UUID, body: KararOyUpdate,
               user: CurrentUser = Depends(require_role("user"))) -> dict:
    """Onay kümemi değiştir. Herkes oy verdiyse karar hemen kapanır."""
    ben = UUID(user.user_id)
    await _uye_karari(karar_id, ben)
    try:
        herkes = await kr.oyla(get_pool(), karar_id, ben, list(dict.fromkeys(body.business_idler)))
    except kr.KararHata as e:
        raise _hata(e)
    if herkes:
        await _kapat_ve_bildir(karar_id)
    else:
        await _duyur(await kr.uye_idleri(get_pool(), karar_id), karar_id)
    return await _ayrinti_json(karar_id, ben)


@router.post("/kararlar/{karar_id}/kapat")
async def kapat(karar_id: UUID, user: CurrentUser = Depends(require_role("user"))) -> dict:
    """Kuran oylamayı erken bitirir (herkesin oyunu beklemeden)."""
    ben = UUID(user.user_id)
    karar = await _uye_karari(karar_id, ben)
    if karar["kuran_id"] != ben:
        raise HTTPException(status_code=403, detail="Oylamayı yalnızca kuran kişi bitirebilir.")
    if karar["durum"] != "acik":
        raise HTTPException(status_code=409, detail="Bu karar zaten kapandı.")
    await _kapat_ve_bildir(karar_id)
    return await _ayrinti_json(karar_id, ben)


@router.delete("/kararlar/{karar_id}", status_code=204)
async def iptal(karar_id: UUID, user: CurrentUser = Depends(require_role("user"))) -> None:
    """Kuran kararı iptal eder (sonuç çıkmaz, push gitmez; açık ekranlar tazelenir)."""
    ben = UUID(user.user_id)
    await _uye_karari(karar_id, ben)
    try:
        await kr.iptal(get_pool(), karar_id, ben)
    except kr.KararHata as e:
        raise _hata(e)
    try:
        await event_bus.get_queue().zrem(event_bus.KARAR_ZAMANLAYICI_KEY, str(karar_id))
    except Exception:
        pass
    await _duyur(await kr.uye_idleri(get_pool(), karar_id), karar_id)


# ---------------------------------------------------------------------------
# internal — cekilis-worker `karar:zamanlayici` turu çağırır (gateway dışarı açmaz)
# ---------------------------------------------------------------------------
@router.post("/internal/karar/zamanlayici", dependencies=[Depends(require_internal_token)])
async def internal_zamanlayici(karar_id: UUID = Query()) -> dict:
    """Süresi dolan kararı kapatır. Zaten kapalı/iptal/yok → no-op 200 (worker ZSET'ten düşürür)."""
    karar = await kr.karar_satiri(get_pool(), karar_id)
    if karar is None:
        return {"kapandi": False}
    return {"kapandi": await _suresi_gectiyse_kapat(karar)}
