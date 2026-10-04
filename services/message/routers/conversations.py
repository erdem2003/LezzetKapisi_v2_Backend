"""
Sohbet uçları — /message-api/conversations/* (+ işletme engelleme, mesaj şikâyeti)

Üç yetki katmanı burada birlikte çalışır:
  kimlik  → get_current_user (401)
  rol     → require_role (403)          — işletme sohbet AÇAMAZ, yalnız cevaplar
  taraf   → katilimci_mi (403)          — sohbetin tarafı değilsen okuyamazsın

Ürün kuralları:
  • dm açmak için ARKADAŞ olmak şart (istek aşamasında mesaj yok).
  • İşletme sohbetini yalnızca kullanıcı açar; işletme kapatabilir (messaging_enabled).
  • İşletme bir kullanıcıyı engelleyebilir; kullanıcılar birbirini ENGELLEYEMEZ
    (arkadaşlıktan çıkarma + sessiz filtre var — bkz. friends_repo).
"""

import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared import event_bus
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_auth import require_internal_token
from shared.ratelimit import rate_limit

from services.message import business_client, user_client
from services.message.db import get_pool
from services.message.repository import chat_repo as cr
from services.message.repository import friends_repo as fr
from services.message.repository import karar_repo as kr
from services.message.routers import ws as gercek_zamanli
from services.message.schemas import (
    BlockCreate,
    BlockOut,
    ConversationCreate,
    ConversationOut,
    MessageCreate,
    MessageOut,
    MessageReportCreate,
    ReadReceiptOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/message-api", tags=["sohbet"])

# Mesaj yazma sınırı: saatte 300 mesaj (saniyede ~1 sürekli yazma). İnsan hızının
# üstünde, bot hızının altında.
MESAJ_LIMITI = rate_limit("message_send", limit=300, window_s=3600)


def _conv_out(row, kimlik: UUID) -> dict:
    """Satırı API biçimine çevirir: karşı tarafı tek alanda verir."""
    return dict(row) | {"other_id": cr.karsi_taraf(row, kimlik)}


async def _sohbet_ve_yetki(conversation_id: UUID, user: CurrentUser):
    """Sohbeti getirir ve çağıranın tarafı olduğunu doğrular.

    404/403 ayrımı bilinçli: var olmayan sohbet 404, başkasının sohbeti 403 DEĞİL
    yine 404 — "bu id'de bir sohbet var" bilgisi bile sızmamalı."""
    conv = await cr.sohbet_getir(get_pool(), conversation_id)
    if conv is None or not cr.katilimci_mi(conv, UUID(user.user_id), user.role):
        raise HTTPException(status_code=404, detail="Sohbet bulunamadı.")
    return conv


# ---------------------------------------------------------------------------
# Sohbet açma / listeleme
# ---------------------------------------------------------------------------
@router.post("/conversations", status_code=201, response_model=ConversationOut)
async def sohbet_ac(body: ConversationCreate, user: CurrentUser = Depends(require_role("user"))):
    """Sohbet aç (yalnız kullanıcı). İdempotent: var olan sohbet varsa o döner."""
    if (body.other_user_id is None) == (body.business_id is None):
        raise HTTPException(
            status_code=422, detail="Ya bir kullanıcı ya da bir işletme seçmelisin."
        )

    pool = get_pool()
    ben = UUID(user.user_id)

    if body.other_user_id is not None:
        if body.other_user_id == ben:
            raise HTTPException(status_code=422, detail="Kendinle sohbet açamazsın.")
        if not await fr.arkadas_mi(pool, ben, body.other_user_id):
            raise HTTPException(
                status_code=403, detail="Yalnızca arkadaşlarınla mesajlaşabilirsin."
            )
        conv = await cr.dm_getir_veya_ac(pool, ben, body.other_user_id)
        return _conv_out(conv, ben)

    await _isletme_yazilabilir_mi(body.business_id, ben)
    conv = await cr.isletme_sohbeti_getir_veya_ac(pool, ben, body.business_id)
    return _conv_out(conv, ben)


@router.get("/conversations", response_model=list[ConversationOut])
async def sohbetlerim(
    limit: int = Query(50, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
):
    """Sohbet listesi: son mesaj + okunmamış sayısı (tek sorgu, N+1 yok).

    Hem kullanıcı hem işletme çağırabilir — işletme kendi panelindeki 'Mesajlar'
    listesini buradan alır."""
    kimlik = UUID(user.user_id)
    rows = await cr.sohbetlerim(get_pool(), kimlik, user.role, limit)
    return [_conv_out(r, kimlik) for r in rows]


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
async def mesajlar(
    conversation_id: UUID,
    before: datetime | None = Query(None, description="Bu andan ESKİ mesajlar (geçmişe kaydırma)"),
    after: datetime | None = Query(None, description="Bu andan YENİ mesajlar (yeniden bağlanma)"),
    limit: int = Query(50, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
):
    """İmleçli sayfalama. `after` çevrimdışıyken kaçırılanları kayıpsız getirir —
    WebSocket duyurusu kaybolsa bile mesaj kaybolmaz (F4 sözleşmesi)."""
    if before is not None and after is not None:
        raise HTTPException(status_code=422, detail="before ve after birlikte verilemez.")
    await _sohbet_ve_yetki(conversation_id, user)
    rows = await cr.mesajlar(get_pool(), conversation_id, before=before, after=after, limit=limit)
    return [dict(r) for r in rows]


@router.post("/conversations/{conversation_id}/messages", status_code=201, response_model=MessageOut)
async def mesaj_gonder(
    conversation_id: UUID,
    body: MessageCreate,
    user: CurrentUser = Depends(MESAJ_LIMITI),
):
    """Mesaj gönder.

    Sıra: yetki → kural (arkadaşlık/engel/ayar) → DB → bildirim.
    Duyuru (Pub/Sub) F4'te bu noktaya eklenecek; veritabanı yazması DAİMA önce
    gelir, çünkü gerçek kayıt odur."""
    if body.kind != "text" and body.ref_id is None:
        raise HTTPException(status_code=422, detail="Kart paylaşımında ref_id zorunlu.")

    pool = get_pool()
    kimlik = UUID(user.user_id)
    conv = await _sohbet_ve_yetki(conversation_id, user)

    if conv["kind"] == "dm":
        # Arkadaşlık bozulduysa sohbet okunmaya devam eder ama yeni mesaj yazılamaz:
        # "çıkardım ama hâlâ yazabiliyor" durumu olmasın.
        oteki = cr.karsi_taraf(conv, kimlik)
        if not await fr.arkadas_mi(pool, kimlik, oteki):
            raise HTTPException(status_code=403, detail="Artık arkadaş değilsiniz.")
    else:
        kullanici_id = conv["user_low"]
        isletme_id = conv["business_id"]
        if await cr.engelli_mi(pool, isletme_id, kullanici_id):
            # Engelli kullanıcı yazamaz; işletme kendi engellediğine de yazamaz
            # (engel iki yönlü sessizliktir, tek yönlü ayrıcalık değil).
            raise HTTPException(status_code=403, detail="Bu sohbet kapatılmış.")
        if user.role == "user":
            await _isletme_yazilabilir_mi(isletme_id, kimlik)

    row = await cr.mesaj_yaz(
        pool, conversation_id, kimlik, user.role, body.body, body.kind, body.ref_id
    )

    # SIRA ÖNEMLİ: veritabanı → duyuru → bildirim.
    # Duyuru önce gitseydi, yazma patladığında alıcı olmayan bir mesaj görürdü.
    alici = cr.karsi_taraf(conv, kimlik)
    await gercek_zamanli.yayinla(
        str(alici), {"type": "message.new", "message": _msg_json(row)}
    )
    # Push HER mesajda gider (2026-09-25 kararı). Önceki kural "alıcı WebSocket'le
    # bağlıysa gönderme" idi; ama bağlı olmak o sohbeti GÖRMEK demek değil — uygulama
    # açıkken başka ekrandaki kullanıcı bildirimi kaçırıyordu. Ayrıca çok replica'da
    # sunucu bağlılığı zaten yalnız kendi sürecinde biliyordu. Artık "gürültü mü?"
    # kararını ekranı bilen taraf verir: mobil, AYNI sohbet açıksa bildirimi bastırır.
    await _bildir(conv, kimlik, user.role, body.body, body.kind)
    return dict(row)


@router.post("/conversations/{conversation_id}/read", response_model=ReadReceiptOut)
async def okundu(conversation_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Okundu imlecini şimdiye çek ve karşı tarafa duyur (çift tik)."""
    conv = await _sohbet_ve_yetki(conversation_id, user)
    kimlik = UUID(user.user_id)
    an = await cr.okundu_isaretle(get_pool(), conversation_id, kimlik)
    # Çift tik: karşı taraf "okundu" bilgisini anında görsün.
    await gercek_zamanli.yayinla(
        str(cr.karsi_taraf(conv, kimlik)),
        {"type": "message.read", "conversation_id": str(conversation_id),
         "reader_id": str(kimlik), "last_read_at": an.isoformat()},
    )
    return {"conversation_id": conversation_id, "last_read_at": an}


# ---------------------------------------------------------------------------
# İşletme engelleme (yalnız işletme) ve mesaj şikâyeti (herkes)
# ---------------------------------------------------------------------------
@router.post("/business/blocks", status_code=204)
async def engelle(body: BlockCreate, user: CurrentUser = Depends(require_role("business"))):
    """İşletme bir kullanıcıyı engeller: o kullanıcı artık bu işletmeye yazamaz.

    Kullanıcılar arasında böyle bir uç YOKTUR (ürün kararı): orada arkadaşlıktan
    çıkarma + sessiz istek filtresi var."""
    await cr.engelle(get_pool(), UUID(user.user_id), body.user_id, body.reason)


@router.delete("/business/blocks/{user_id}", status_code=204)
async def engeli_kaldir(user_id: UUID, user: CurrentUser = Depends(require_role("business"))):
    if not await cr.engeli_kaldir(get_pool(), UUID(user.user_id), user_id):
        raise HTTPException(status_code=404, detail="Bu kullanıcı engelli değil.")


@router.get("/business/blocks", response_model=list[BlockOut])
async def engellenenler(user: CurrentUser = Depends(require_role("business"))):
    rows = await cr.engellenenler(get_pool(), UUID(user.user_id))
    return [dict(r) for r in rows]


@router.post("/messages/{message_id}/report", status_code=204)
async def mesaji_bildir(
    message_id: UUID,
    body: MessageReportCreate,
    user: CurrentUser = Depends(get_current_user),
):
    """Mesajı moderasyona bildir. Mesaj SİLİNMEZ; karar admin'in (F6)."""
    pool = get_pool()
    msg = await cr.mesaj_getir(pool, message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="Mesaj bulunamadı.")
    await _sohbet_ve_yetki(msg["conversation_id"], user)   # yalnız sohbetin tarafı bildirebilir
    if UUID(user.user_id) == msg["sender_id"]:
        raise HTTPException(status_code=422, detail="Kendi mesajını bildiremezsin.")
    await cr.sikayet_et(pool, message_id, UUID(user.user_id), body.reason)


# ---------------------------------------------------------------------------
# internal — admin moderasyon kuyruğu (gateway dışarı açmaz)
# ---------------------------------------------------------------------------
@router.get("/internal/message-reports", dependencies=[Depends(require_internal_token)])
async def internal_sikayetler(
    status: str = Query("pending", pattern="^(pending|reviewed|removed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict]:
    """İÇ UÇ — admin paneli bunu Business servisi üzerinden okur (#57 deseni)."""
    rows = await cr.sikayetler(get_pool(), status, limit, offset)
    return [
        {k: (str(v) if isinstance(v, UUID) else v.isoformat() if hasattr(v, "isoformat") else v)
         for k, v in dict(r).items()}
        for r in rows
    ]


@router.post("/internal/message-reports/{report_id}/resolve",
             status_code=204, dependencies=[Depends(require_internal_token)])
async def internal_sikayet_karar(report_id: UUID, status: str = Query(pattern="^(reviewed|removed)$")):
    """İÇ UÇ — 'removed' mesaj metnini kaldırır, satırı silmez (denetlenebilirlik)."""
    await cr.sikayeti_karara_bagla(get_pool(), report_id, status)


# ---------------------------------------------------------------------------
# admin — moderasyon (role=admin; #57'deki admin router deseninin aynısı)
# ---------------------------------------------------------------------------
@router.get("/admin/message-reports")
async def admin_sikayetler(
    status: str = Query("pending", pattern="^(pending|reviewed|removed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: CurrentUser = Depends(require_role("admin")),
) -> list[dict]:
    """Bildirilen mesajlar, tek kuyrukta. internal uçla AYNI gövde — tek farkı
    dependency: require_internal_token yerine require_role("admin")."""
    return await internal_sikayetler(status=status, limit=limit, offset=offset)


@router.post("/admin/message-reports/{report_id}/resolve", status_code=204)
async def admin_sikayet_karar(
    report_id: UUID,
    status: str = Query(pattern="^(reviewed|removed)$"),
    admin: CurrentUser = Depends(require_role("admin")),
) -> None:
    """'reviewed' = mesaj kalsın, 'removed' = metni kaldır (satır durur, denetlenebilir)."""
    await cr.sikayeti_karara_bagla(get_pool(), report_id, status)
    # Faz 9: mesaj sahibini denetim kaydına ekle (metin EKLENMEZ — mahremiyet).
    ayrinti: dict = {"karar": status}
    sahip = await get_pool().fetchval(
        "SELECT m.sender_id FROM message_reports r JOIN messages m USING (message_id) "
        "WHERE r.report_id = $1", report_id,
    )
    if sahip:
        ayrinti["kullanici_id"] = str(sahip)
    await event_bus.denetim_kaydi(
        admin.user_id, "mesaj_sikayeti_" + ("kaldirildi" if status == "removed" else "onaylandi"),
        "mesaj_sikayeti", str(report_id), ayrinti,
    )


@router.post("/internal/businesses/{business_id}/messaging", status_code=204,
             dependencies=[Depends(require_internal_token)])
async def internal_mesajlasma_durumu(business_id: UUID, enabled: bool = Query(...)) -> None:
    """İÇ UÇ — Business servisi, işletme mesajlaşmayı açıp kapatınca çağırır.

    Anahtar business_db'de, sohbetler burada: business servisi kimin sohbeti olduğunu
    bilemez (cross-DB yok), o yüzden olayı biz yayarız. Açık sohbet ekranı girişi hemen
    kilitler/açar — önceden kullanıcı ancak mesaj göndermeyi deneyince fark ediyordu.
    Yalnız ANLIK bilgidir: ekran açılışta durumu zaten işletme profilinden okur."""
    for r in await cr.isletme_sohbetleri(get_pool(), business_id):
        await gercek_zamanli.yayinla(
            str(r["user_low"]),
            {"type": "business_messaging", "conversation_id": str(r["conversation_id"]),
             "business_id": str(business_id), "enabled": enabled},
        )


@router.delete("/internal/accounts/{sub_id}", status_code=204,
               dependencies=[Depends(require_internal_token)])
async def internal_hesap_sil(sub_id: UUID) -> None:
    """İÇ UÇ — Account Worker (#18, KVKK) çağırır.

    İKİ FARKLI DAVRANIŞ, bilinçli:
      • Arkadaşlıklar, istekler ve sessiz filtre kayıtları SİLİNİR — bunlar
        silinen kişinin ilişkileridir, karşı tarafta durmalarının anlamı yok.
      • Mesaj METİNLERİ KALIR, yalnız gönderen kimliği anonimleşir. Karşı tarafın
        sohbet geçmişi delik deşik olmasın diye (yorumlarda verilen kararın aynısı).

    İdempotent: kayıt yoksa da 204 — aynı event iki kez işlenirse sonuç değişmez."""
    pool = get_pool()
    silinen = await fr.kullaniciyi_temizle(pool, sub_id)
    anonim = await cr.kullaniciyi_anonimlestir(pool, sub_id)
    # Faz 12: karar üyelikleri ve oyları silinir, kurduğu açık kararlar iptal olur.
    karar = await kr.kullaniciyi_temizle(pool, sub_id)
    logger.info("KVKK temizligi: sub=%s arkadaslik=%d mesaj_anonim=%d karar_uyelik=%d",
                sub_id, silinen, anonim, karar)


# ---------------------------------------------------------------------------
# yardımcılar
# ---------------------------------------------------------------------------
def _msg_json(row) -> dict:
    """Mesaj satırını WebSocket için düz JSON'a çevirir (UUID/datetime → str)."""
    return {
        "message_id": str(row["message_id"]),
        "conversation_id": str(row["conversation_id"]),
        "sender_id": str(row["sender_id"]),
        "sender_role": row["sender_role"],
        "kind": row["kind"],
        "ref_id": str(row["ref_id"]) if row["ref_id"] else None,
        "body": row["body"],
        "created_at": row["created_at"].isoformat(),
    }


async def _isletme_yazilabilir_mi(business_id: UUID, kullanici_id: UUID) -> None:
    """İşletme ayarı + engel kontrolü. Uymuyorsa uygun HTTP hatasını fırlatır."""
    if await cr.engelli_mi(get_pool(), business_id, kullanici_id):
        # "Engellendin" demek yerine sohbetin kapalı olduğunu söylüyoruz: engel
        # bilgisini sızdırmak kullanıcıyı işletmeyle karşı karşıya getirirdi.
        raise HTTPException(status_code=403, detail="Bu işletmeye şu anda mesaj gönderilemiyor.")
    try:
        ayar = await business_client.mesajlasma_ayari(business_id)
    except business_client.BusinessErisilemiyor:
        raise HTTPException(
            status_code=503,
            detail="İşletme bilgisine şu an ulaşılamıyor, birazdan tekrar dene.",
        )
    if ayar.get("bulunamadi"):
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
    if not ayar.get("messaging_enabled", True):
        raise HTTPException(status_code=403, detail="Bu işletme mesajlaşmayı kapatmış.")


async def _gonderen_adi(conv, gonderen: UUID, rol: str) -> str | None:
    """Bildirim başlığı: işletme yazdıysa işletme adı, kullanıcı yazdıysa kullanıcı adı.
    Bulunamazsa None → push worker şablon başlığı ("Yeni mesaj") kullanır."""
    try:
        if rol == "business":
            ayar = await business_client.mesajlasma_ayari(conv["business_id"])
            return ayar.get("business_name")
        return await user_client.kullanici_adi(gonderen)
    except Exception as e:
        logger.warning("Gonderen adi cozulemedi: %s", e)
        return None


async def _bildir(conv, gonderen: UUID, rol: str, metin: str, tur: str = "text") -> None:
    """Yeni mesaj bildirimi — BEST EFFORT (kuyruk yazılamazsa mesaj yine gitti).

    Her mesajda çağrılır (bkz. mesaj_gonder); aynı sohbet ekrandaysa mobil bastırır.

    data alanları mobilin "dokununca hangi sohbet" sorusunun cevabı: conversation_id +
    kind + from_id. from_id alıcıya göre "karşı taraf"tır — işletme sohbetinde işletme
    yazdıysa business_id (= işletme hesabının kimliği), kullanıcı yazdıysa user_id."""
    try:
        alici = cr.karsi_taraf(conv, gonderen)
        if tur == "business_card":
            ozet = f"İşletme kartı paylaştı: {metin}"
        elif tur == "menu_card":
            ozet = f"Yemek kartı paylaştı: {metin}"
        else:
            ozet = metin
        ozet = ozet if len(ozet) <= 80 else ozet[:77] + "..."
        olay = {"type": event_bus.EVENT_PUSH_NEW_MESSAGE, "recipient_id": str(alici),
                "body": ozet, "conversation_id": str(conv["conversation_id"]),
                "kind": conv["kind"], "from_id": str(gonderen)}
        baslik = await _gonderen_adi(conv, gonderen, rol)
        if baslik:
            olay["title"] = baslik
        await event_bus.publish(event_bus.STREAM_PUSH, olay)
    except Exception as e:
        logger.warning("Mesaj bildirimi kuyruga birakilamadi (mesaj yine de gitti): %s", e)
