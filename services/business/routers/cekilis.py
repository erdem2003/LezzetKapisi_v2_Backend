"""
İşletme çekilişi (#51) — /business-api/cekilisler ve kupon kullanım uçları.

Tasarımın GEREKÇESİ burada tekrar anlatılmaz — tek doğruluk kaynağı `hafiza/cekilis.md`.
Bu dosya yalnızca o dokümanın kodu; commit-reveal matematiği (taahhüt/seed/skor) BİLEREK
`cekilis_repo.py`'de değil BURADA — repository yalnızca satırları okur/yazar, hesaplama
router'da (cekilis_repo.py başlık yorumuyla aynı gerekçe).
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from shared import drand, event_bus, qr_sign
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_auth import internal_headers, require_internal_token
from shared.ratelimit import rate_limit

from services.business.config import settings
from services.business.db import get_pool
from services.business.repository import businesses_repo as br
from services.business.repository import campaigns_repo as c_repo
from services.business.repository import cekilis_repo as cr
from services.business.schemas import (
    CekilisCreate,
    CekilisDogrulaOut,
    CekilisKatilRequest,
    CekilisNearbyOut,
    CekilisOut,
    KatilResponse,
    KuponKullanRequest,
    KuponOut,
)

router = APIRouter(prefix="/business-api", tags=["cekilis"])
logger = logging.getLogger("business")

# CHECKIN_LIMITI'nden AYRI scope: aynı kullanıcı hem check-in hem çekilişe katılabilir,
# biri diğerinin kotasını yemesin (businesses.py'deki desenin aynısı).
CEKILIS_KATIL_LIMITI = rate_limit("cekilis_katil", limit=10, window_s=3600)


async def _menu_ozet(menu_id: UUID) -> dict | None:
    """Menu servisinin internal ucundan ürünün business_id'sini ve aktifliğini okur.

    menu_db'de yaşayan veriye cross-DB JOIN atılamaz (database-per-service) — tek
    satırlık özet HTTP ile taşınır (menu.py'deki `_business_ids_for_city` deseninin
    ters yönü). 404 → None; diğer hatalar (menu servisi erişilemiyor vb.) fırlatılır,
    fail-open bir çekiliş açmaya izin verilmez."""
    url = f"{settings.menu_service_url}/menu-api/internal/menu/{menu_id}/ozet"
    async with httpx.AsyncClient(timeout=5) as client:
        resp = await client.get(url, headers=internal_headers())
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Çekiliş aç — commit-reveal taahhüdü katılım açılmadan ÖNCE yayınlanır
# ---------------------------------------------------------------------------
@router.post("/cekilisler", status_code=201, response_model=CekilisOut)
async def create_cekilis(
    body: CekilisCreate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Çekiliş aç. seed YALNIZCA `cekilis_gizli`ye yazılır, yanıtta hiçbir zaman dönmez —
    dışarı görünen tek şey `taahhut` (sha256(seed)). cekilis.md §5.1."""
    ozet = await _menu_ozet(body.menu_id)
    if ozet is None or ozet["business_id"] != user.user_id or not ozet["active"]:
        raise HTTPException(
            status_code=404,
            detail="Menü öğesi bulunamadı, bu işletmeye ait değil ya da aktif değil.",
        )

    seed = secrets.token_bytes(32)
    taahhut = hashlib.sha256(seed).hexdigest()
    simdi = datetime.now(timezone.utc)
    katilim_bitis = simdi + timedelta(hours=body.katilim_saat)

    # --- drand round taahhüdü — OPSİYONEL katman (cekilis.md §5.3) ----------------
    # Katılım bitişine denk gelecek round'u ŞİMDİDEN, katılım açılmadan önce taahhüt
    # ederiz; o round'un İÇERİĞİ üretilme anına kadar KİMSE bilemez (platform dahil) —
    # bu, "platform kendi hesabını öğütür" boşluğunu kapatan katman. BEST-EFFORT:
    # drand erişilemezse None kalır, çekiliş yine de açılır (kritik bir garanti DEĞİL,
    # yalnızca güçlendirici — DB transaction'ına GİRMEDEN ÖNCE hesaplanır).
    drand_round = None
    try:
        drand_round = await drand.round_for_time(katilim_bitis.timestamp())
    except Exception as e:
        logger.warning("drand round hesaplanamadi (seed-tek moda dusulecek): %s", e)

    pool = get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await cr.create(
                conn, UUID(user.user_id), body.menu_id, ozet["food_name"], body.odul_adet,
                taahhut, simdi, katilim_bitis, body.kupon_gecerlilik_gun, body.katilim_yaricap_m,
                drand_round=drand_round,
            )
            # Tohum, taahhütle AYNI transaction'da yazılır: taahhüt yayınlandıktan sonra
            # tohumsuz bir çekiliş asla var olmamalı (cekilis.md §5.1).
            await cr.save_seed(conn, row["cekilis_id"], seed)

    # --- Zamanlayıcıya kaydet — KRİTİK, best-effort DEĞİL (cekilis.md §6.3) --------
    # Bu kayıt olmadan çekiliş ASLA otomatik çekilmez: #21 e-posta doğrulama kodu ve
    # KVKK hesap silme ile AYNI kategoride bir garanti ("kuyruğa yazılamazsa 503") —
    # aşağıdaki (b) bildiriminden FARKLI, o isteğe bağlı bu FONKSİYONEL bir zorunluluk.
    # ZADD başarısız olursa çekiliş burada İPTAL edilir (mark_cancelled): DB'de
    # "katilima_acik" ama hiç çekilmeyecek, sahipsiz bir satır bırakmamak için —
    # kullanıcı 503 alır ve baştan dener, sistemde yarım kalmış çekiliş kalmaz.
    try:
        await event_bus.get_queue().zadd(
            event_bus.CEKILIS_ZAMANLAYICI_KEY,
            {str(row["cekilis_id"]): katilim_bitis.timestamp()},
        )
    except Exception as e:
        logger.warning("cekilis zamanlayiciya kaydedilemedi, cekilis iptal ediliyor: %s", e)
        await cr.mark_cancelled(pool, row["cekilis_id"])
        raise HTTPException(
            status_code=503, detail="Çekiliş zamanlayıcıya kaydedilemedi, tekrar dene.",
        )

    # --- (b) "Yeni çekiliş" bildirimi — best-effort, create_campaign'in AYNISI -----
    try:
        alicilar = await c_repo.followers_nearby(pool, UUID(user.user_id), 0)
        for alici in alicilar:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_CEKILIS_YENI,
                    "recipient_id": alici,
                    "title": "Yeni çekiliş",
                    "body": f"{ozet['food_name']} için çekiliş başladı",
                    "business_id": str(user.user_id),
                    "cekilis_id": str(row["cekilis_id"]),
                },
            )
    except Exception as e:
        logger.warning("cekilis bildirimi yayinlanamadi (cekilis yine de acik): %s", e)

    return dict(row)


# ---------------------------------------------------------------------------
# Akış uçları — campaigns/feed deseninin kardeşi (cekilis.md §9)
# ---------------------------------------------------------------------------
@router.get("/cekilisler/feed", response_model=list[CekilisOut])
async def cekilis_feed(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Ana akış: katılıma açık ve süresi dolmamış tüm çekilişler, en yeni önce."""
    rows = await cr.feed(get_pool(), limit, offset)
    return [dict(r) for r in rows]


@router.get("/cekilisler/yakinimdaki", response_model=list[CekilisNearbyOut])
async def cekilis_yakinimdaki(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_m: int = Query(10_000, ge=100, le=100_000),
    limit: int = Query(20, ge=1, le=50),
    user: CurrentUser = Depends(get_current_user),
):
    """Yakınımdaki çekilişler — PostGIS mesafesi, `list_nearby` deseninin aynısı."""
    rows = await cr.nearby(get_pool(), lat, lng, radius_m, limit)
    return [dict(r) for r in rows]


@router.get("/businesses/{business_id}/cekilisler", response_model=list[CekilisOut])
async def business_cekilisler(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """İşletme sayfasındaki ŞU AN katılıma açık çekilişler."""
    rows = await cr.active_for_business(get_pool(), business_id)
    return [dict(r) for r in rows]


@router.get("/cekilisler/mine", response_model=list[CekilisOut])
async def my_cekilisler(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_role("business")),
):
    """İşletmenin TÜM çekilişleri (süresi dolmuş/çekilmiş dâhil) — kendi panelinde görsün."""
    rows = await cr.list_own(get_pool(), UUID(user.user_id), limit, offset)
    return [dict(r) for r in rows]


@router.get("/cekilisler/kuponlarim", response_model=list[KuponOut])
async def kuponlarim(user: CurrentUser = Depends(get_current_user)):
    """Kullanıcının TÜM kuponları (aktif/kullanılmış/süresi dolmuş) — mobil "Kuponlarım" ekranı."""
    rows = await cr.my_coupons(get_pool(), UUID(user.user_id))
    return [dict(r) for r in rows]


# ⚠️ `/cekilisler/{cekilis_id}` MUTLAKA yukarıdaki tüm sabit `/cekilisler/xxx` yollarından
# (feed, yakinimdaki, mine, kuponlarim) SONRA tanımlanmalı — FastAPI rotaları TANIMLANMA
# SIRASINA göre eşler; önce gelseydi "feed"/"kuponlarim" gibi sabit yolları da {cekilis_id}
# olarak yutardı. 3+ segmentli yollarla (`.../katil`, `.../dogrula`) çakışma YOK, onlar
# zaten farklı segment sayısıyla ayrışıyor.
@router.get("/cekilisler/{cekilis_id}", response_model=CekilisOut)
async def get_cekilis(cekilis_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Tek çekiliş detayı — Detay+Katılım ekranı açılışında çağrılır."""
    row = await cr.get(get_pool(), cekilis_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Çekiliş bulunamadı.")
    return dict(row)


# ---------------------------------------------------------------------------
# Katılım — mesafeyi SUNUCU ölçer (cekilis.md §6.1)
# ---------------------------------------------------------------------------
@router.post("/cekilisler/{cekilis_id}/katil", response_model=KatilResponse)
async def katil_cekilis(
    cekilis_id: UUID,
    body: CekilisKatilRequest,
    user: CurrentUser = Depends(CEKILIS_KATIL_LIMITI),   # kimlik de buradan gelir
):
    """Çekilişe katıl. Katılım yarıçapı, kupon kullanımındaki 150 m'den AYRI ve çok
    daha geniş (varsayılan ~10 km — "bölgedesin" demek yeter, cekilis.md §6.1)."""
    pool = get_pool()
    row = await cr.get(pool, cekilis_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Çekiliş bulunamadı.")
    if row["durum"] != "katilima_acik" or row["katilim_bitis"] <= datetime.now(timezone.utc):
        raise HTTPException(status_code=409, detail="Bu çekilişin katılım penceresi kapandı.")

    # #49'daki iki ucuz fren — CheckInCreate ile aynı gerekçe (cekilis.md §6.1).
    if body.is_mock:
        raise HTTPException(status_code=409, detail="Sahte konum algılandı; katılım kabul edilemez.")
    if body.accuracy_m is not None and body.accuracy_m > settings.checkin_max_accuracy_m:
        raise HTTPException(status_code=409,
                            detail="Konum hassasiyeti düşük. Açık alana çıkıp tekrar dene.")

    mesafe = await br.measure_distance(pool, row["business_id"], body.latitude, body.longitude)
    if mesafe is None:
        raise HTTPException(status_code=404,
                            detail="İşletme bulunamadı ya da konumu tanımlı değil.")
    if mesafe > row["katilim_yaricap_m"]:
        raise HTTPException(
            status_code=409,
            detail=f"Çekilişin bölgesine çok uzaktasın (~{int(mesafe)} m).",
        )

    katildi = await cr.join(pool, cekilis_id, UUID(user.user_id), mesafe)
    if not katildi:
        raise HTTPException(status_code=409, detail="Bu çekilişe zaten katıldın.")

    return {"cekilis_id": cekilis_id, "mesafe_m": round(mesafe, 1), "katildi": True}


# ---------------------------------------------------------------------------
# internal — #51: çekiliş-worker katılım penceresi kapanınca bu ucu POST eder
# ---------------------------------------------------------------------------
@router.post("/internal/cekilisler/{cekilis_id}/cek",
             dependencies=[Depends(require_internal_token)])
async def cek_cekilis(cekilis_id: UUID):
    """İÇ UÇ — cekilis-worker çağırır (zamanlayıcı, cekilis.md §6.3: worker DB'ye
    DOKUNMAZ, yalnızca bu ucu POST eder). Skorları hesaplar, kazananları belirler,
    tohumu açıklar, kuponları oluşturur.

    Katılımcı yoksa çekiliş İPTAL edilir — çekilecek kimse yok, tohum AÇIKLANMAZ
    (açıklanan ama hiç kullanılmamış bir tohum, ileride "neden açıklandı" sorusu
    doğururdu, boşuna)."""
    pool = get_pool()
    row = await cr.get(pool, cekilis_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Çekiliş bulunamadı.")
    if row["durum"] != "katilima_acik":
        raise HTTPException(status_code=409, detail="Çekiliş zaten çekilmiş ya da iptal edilmiş.")

    katilimcilar = await cr.participant_ids(pool, cekilis_id)
    if not katilimcilar:
        await cr.mark_cancelled(pool, cekilis_id)
        return {"durum": "iptal", "kazananlar": []}

    seed = await cr.get_seed(pool, cekilis_id)
    if seed is None:
        # Olmaması gereken durum: taahhüt + tohum `create` içinde AYNI transaction'da
        # yazılıyordu. Yine de fail-closed davranırız — tohumsuz çekiliş çekilemez.
        raise HTTPException(status_code=500, detail="Çekilişin tohumu bulunamadı.")

    # --- drand katmanı — OPSİYONEL, BEST-EFFORT (cekilis.md §5.3) -----------------
    # Round taahhüt edilmişse (create sırasında `drand_round` doldurulduysa) şimdi
    # İÇERİĞİNİ çekmeyi deneriz. Başarılıysa final_seed = HMAC(seed, rastgelelik) —
    # tohum tek başına DEĞİL, platformun taahhüt anında bilemediği bir bileşenle
    # birlikte skor üretir. Erişilemezse (drand düşük, round henüz üretilmedi vb.)
    # SESSİZCE değil `drand_kullanildi=False` ile GÖRÜNÜR biçimde tohum-tek moduna
    # düşülür — çekiliş yine de tamamlanır, bu kritik bir garanti DEĞİL.
    final_seed = seed
    drand_kullanildi = False
    if row["drand_round"] is not None:
        try:
            rastgelelik = await drand.fetch_randomness(row["drand_round"])
            if rastgelelik is not None:
                final_seed = hmac.new(seed, rastgelelik, hashlib.sha256).digest()
                drand_kullanildi = True
        except Exception as e:
            logger.warning("drand rastgeleligi alinamadi (tohum-tek moda dusuldu): %s", e)

    # Skor: HMAC-SHA256(key=final_seed, msg=f"{cekilis_id}:{user_id}") — artan sırayla
    # ilk odul_adet kazanır (cekilis.md §5.1). cekilis_id mesaja girer ki çekilişler
    # arası korelasyon kurulamasın; user_id (katilim_id DEĞİL) platformun seçemediği
    # bir değer.
    def _skor(uid: str) -> str:
        return hmac.new(final_seed, f"{cekilis_id}:{uid}".encode(), hashlib.sha256).hexdigest()

    kazananlar = sorted(katilimcilar, key=_skor)[: row["odul_adet"]]

    if not await cr.mark_drawn(pool, cekilis_id, seed.hex()):
        # Yarış durumu: aynı anda ikinci bir /cek çağrısı geldi, biri kazandı.
        raise HTTPException(status_code=409, detail="Çekiliş zaten çekilmiş.")
    await cr.set_drand_kullanildi(pool, cekilis_id, drand_kullanildi)

    gecerli_bitis = datetime.now(timezone.utc) + timedelta(days=row["kupon_gecerlilik_gun"])
    await cr.create_coupons(pool, cekilis_id, kazananlar, gecerli_bitis)

    # "Kazandın" bildirimi — best-effort: kuponlar zaten oluştu, bildirim gitmese de
    # kupon "Kuponlarım" ekranında görünür (create_campaign deseninin aynısı).
    try:
        for kazanan_id in kazananlar:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_CEKILIS_KAZANDIN,
                    "recipient_id": kazanan_id,
                    "title": "Kazandın!",
                    "body": f"{row['odul_adi']} kazandın — kuponun "
                            f"{row['kupon_gecerlilik_gun']} gün geçerli",
                    "cekilis_id": str(cekilis_id),
                },
            )
    except Exception as e:
        logger.warning("kazanma bildirimi yayinlanamadi (kuponlar yine de olustu): %s", e)

    return {"durum": "cekildi", "kazananlar": kazananlar}


# ---------------------------------------------------------------------------
# Bağımsız doğrulanabilirlik — herkes çağırabilir, herkes yeniden hesaplayabilir
# ---------------------------------------------------------------------------
@router.get("/cekilisler/{cekilis_id}/dogrula", response_model=CekilisDogrulaOut)
async def dogrula_cekilis(cekilis_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """cekilis.md §5.1 + §10: taahhüt + katılımcı listesi + kazananlar döner. Herkes
    `sha256(seed_aciklandi) == taahhut` ve skorları BAĞIMSIZ olarak yeniden hesaplayıp
    doğrulayabilir (bkz. `scripts/cekilis_dogrula.py`).

    seed_aciklandi NULL ise çekiliş henüz çekilmemiştir; katılımcılar yine döner,
    kazananlar boş kalır."""
    pool = get_pool()
    row = await cr.get(pool, cekilis_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Çekiliş bulunamadı.")

    katilimcilar = await cr.participant_ids(pool, cekilis_id)
    kazananlar = await cr.winner_ids(pool, cekilis_id) if row["seed_aciklandi"] else []

    return {
        "cekilis_id": cekilis_id,
        "taahhut": row["taahhut"],
        "seed_aciklandi": row["seed_aciklandi"],
        "katilimcilar": katilimcilar,
        "kazananlar": kazananlar,
        # drand katmanı (cekilis.md §5.3) — round taahhüt edildi mi + çekiliş ANINDA
        # gerçekten kullanıldı mı. Bağımsız doğrulayıcı (scripts/cekilis_dogrula.py)
        # `drand_kullanildi=True` ise final_seed'i BU round'un rastgeleliğiyle kendi
        # başına yeniden üretip skorları öyle hesaplar.
        "drand_round": row["drand_round"],
        "drand_kullanildi": row["drand_kullanildi"],
    }


# ---------------------------------------------------------------------------
# Kupon kullanımı — mevcut QR altyapısını AYNEN kullanır (#47, cekilis.md §7)
# ---------------------------------------------------------------------------
@router.post("/cekilisler/{cekilis_id}/kupon/kullan", response_model=KuponOut)
async def kullan_kupon(
    cekilis_id: UUID,
    body: KuponKullanRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Kazanan, işletmenin masadaki QR'ını okutarak kuponu kullanır.

    SIRA KRİTİK — 2026-08-22'de businesses.py'de yakalanan hatanın burada
    TEKRARLANMAMASI için: QR doğrulaması, "kupon zaten kullanılmış" kısayolundan
    ÖNCE çalışır. Sırayı tersine çevirirsek, süresi dolmuş/kullanılmış bir kuponu
    olan kullanıcı GEÇERSİZ bir QR ile bile anlamlı bir hata yerine "zaten
    kullanılmış" görürdü — QR hiç değerlendirilmeden."""
    pool = get_pool()
    cekilis_row = await cr.get(pool, cekilis_id)
    if cekilis_row is None:
        raise HTTPException(status_code=404, detail="Çekiliş bulunamadı.")

    # 1) QR — SUNUCUDA doğrulanır, b= alanı istenen işletmeyle eşleşmek zorunda.
    cozum = qr_sign.parse_payload(body.qr_payload)
    if cozum is None or cozum[0] != str(cekilis_row["business_id"]) or not qr_sign.verify(*cozum):
        raise HTTPException(status_code=403,
                            detail="QR kodu bu işletmeye ait değil ya da geçersiz.")

    # 2)
    if body.is_mock:
        raise HTTPException(status_code=409, detail="Sahte konum algılandı; kupon kullanılamaz.")

    # 3) — kupon kullanımı, katılımdan FARKLI ve DAR yarıçap kullanır (mevcut
    # CHECKIN_RADIUS_M, cekilis.md §6.1 — "dükkândasın" demek gerekir).
    mesafe = await br.measure_distance(pool, cekilis_row["business_id"],
                                       body.latitude, body.longitude)
    if mesafe is None:
        raise HTTPException(status_code=404,
                            detail="İşletme bulunamadı ya da konumu tanımlı değil.")
    if mesafe > settings.checkin_radius_m:
        raise HTTPException(
            status_code=409,
            detail=f"İşletmeye çok uzaktasın (~{int(mesafe)} m). Yaklaşıp tekrar dene.",
        )

    # 4)
    kupon = await cr.get_coupon(pool, cekilis_id, UUID(user.user_id))
    if kupon is None:
        raise HTTPException(status_code=404, detail="Bu çekilişten kuponun yok.")

    # 5)
    if kupon["durum"] == "kullanildi":
        raise HTTPException(status_code=409, detail="Kupon zaten kullanılmış.")
    if kupon["gecerli_bitis"] < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="Kuponun süresi dolmuş.")

    # 6) — atomik UPDATE, yarış durumuna karşı ikinci güvenlik katmanı.
    if not await cr.redeem_coupon(pool, kupon["kupon_id"], mesafe):
        raise HTTPException(status_code=409, detail="Kupon zaten kullanılmış.")

    # 7) — promosyon=True: bu check-in kuponla açıldı → o pencerede yazılan puan/yorum
    # ortalamadan dışlanır (cekilis.md §4, businesses_repo.recompute_stats).
    await br.create_check_in(
        pool, cekilis_row["business_id"], UUID(user.user_id),
        level=br.LEVEL_QR, lat=body.latitude, lng=body.longitude,
        distance_m=mesafe, accuracy_m=body.accuracy_m,
        window_hours=settings.checkin_window_hours,
        dwell_minutes=settings.checkin_dwell_minutes,
        promosyon=True,
    )

    guncel = await cr.get_coupon(pool, cekilis_id, UUID(user.user_id))
    return dict(guncel)
