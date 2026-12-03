"""
Menü uçları — /menu-api/*

  GET    /food-categories        → 22 yemek kategorisi (YOLO sözlüğü)       [CACHE'li]
  POST   /menu                   → menü öğesi ekle                          [role: business, business_id=sub]
  GET    /menu?business_id=..     → bir işletmenin menüsü (aktif)           [CACHE'li]
  GET    /menu/{id}              → tek öğe detayı
  PATCH  /menu/{id}              → düzenle                                  [yalnızca sahibi: sub==business_id]
  DELETE /menu/{id}             → menüden kaldır (soft: active=false)      [sahibi]

Yetki: token'a güvenilir (JWT imzalı). Sahiplik = menu.business_id == token sub.
Cache (cache-aside): önce cache → miss ise DB → cache'e yaz. Ekle/düzenle/sil olunca
ilgili işletmenin menü cache'i SİLİNİR (invalidasyon). Oynak menu_stats CACHE'lenmez.
"""

import logging
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from shared import cache, event_bus, odul
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.idempotency import Idem, idempotent
from shared.internal_auth import internal_headers, require_internal_token
from shared.kvkk import ANONIM_KULLANICI
from shared.ratelimit import rate_limit

from services.menu.config import settings
from services.menu.db import get_pool
from services.menu.repository import menu_repo
from services.menu.schemas import (
    CommentEditRequest,
    MenuMatchOut,
    MenuMatchRequest,
    ClassifyRequest,
    CommentCreate,
    CommentOut,
    CommentVoteRequest,
    FoodCategoryOut,
    InternalFoodOut,
    InternalRecommendationOut,
    OneriGeriBildirimIn,
    OneriOut,
    InternalTasteProfileOut,
    InternalTriedFoodOut,
    MenuItemCreate,
    MenuItemOut,
    MenuItemUpdate,
    MenuYorumAnaliziOut,
    MyPricePerformanceOut,
    MyStarOut,
    PriceChangeOut,
    PriceIndexOut,
    PricePerformanceRequest,
    ReportCreate,
    ResolveReportRequest,
    StarRequest,
)

# --- #4 — hesap bazlı hız sınırları (business servisindekilerle aynı gerekçe) ---
# Menü tarafındaki yazma uçlarında rol kısıtı da vardır: yıldız / fiyat-performans /
# yorum YALNIZCA müşteri (role=user) tarafından verilir — işletme kendi menüsünü
# puanlayamaz. Rol kontrolü limitle AYNI dependency'de: uçta tek kimlik parametresi
# kalsın, biri unutulup yetki sessizce düşmesin.
YORUM_LIMITI = rate_limit("comment", limit=5, window_s=300, role="user")
OY_LIMITI = rate_limit("star", limit=30, window_s=300, role="user")
BILDIRIM_LIMITI = rate_limit("report", limit=10, window_s=3600)   # bildirmek herkesin hakkı

# #61 — bu eşiğin ALTINDAKİ fiyat oynamaları (yuvarlama, kuruş farkı) bildirim ÜRETMEZ;
# her küçük düzenlemede push atmak "bildirim yorgunluğu" yaratırdı.
FIYAT_BILDIRIM_ESIGI = 0.10   # %10

router = APIRouter(prefix="/menu-api", tags=["menu"])
logger = logging.getLogger("menu")

# --- Cache anahtarları + TTL ---
_MENU_TTL = 24 * 60 * 60          # menü listesi: write'ta invalidate ediliyor, TTL emniyet supabı
_ITEM_TTL = 24 * 60 * 60          # tek öğe detayı: menü ile aynı (statik veri)
_FOODCAT_TTL = 7 * 24 * 60 * 60   # kategoriler: neredeyse hiç değişmez (statik)
_FOODCAT_KEY = "menu:food-categories"
# #32 — haftalık F/P şampiyonları. TTL bir emniyet supabı; asıl tazeleme OLAY GÜDÜMLÜ
# (yeni F/P oyu → Rating Worker → internal recompute → _fp_cache_dusur()).
_FP_TTL = 60 * 60
_FP_KEYSET = "leaderboard:fp:keys"


def _menu_key(business_id: str) -> str:
    return f"menu:business:{business_id}"


def _item_key(menu_id: str) -> str:
    return f"menu:item:{menu_id}"


def _to_json(row) -> dict:
    """asyncpg Record → JSON-güvenli dict (datetime → ISO, UUID → str) — cache + yanıt için."""
    return MenuItemOut.model_validate(dict(row)).model_dump(mode="json")


_STAT_FIELDS = (
    "average_star", "count_star",
    "average_price_performance", "count_price_performance", "count_command",
    "menu_statistic",
    # #49 — doğrulanmış ikizler; _guven_bindir hangisinin gösterileceğine karar verir
    "average_star_verified", "count_star_verified",
    "average_price_performance_verified", "count_price_performance_verified",
    "count_command_verified",
)


def _bildirim_ozeti(metin: str, uzunluk: int = 80) -> str:
    """Bildirim gövdesi için kısa özet (business tarafındaki ikizinin aynısı)."""
    tek_satir = " ".join(metin.split())
    return tek_satir if len(tek_satir) <= uzunluk else tek_satir[: uzunluk - 1] + "…"


def _guven_bindir(d: dict) -> dict:
    """#49 — Yemek için HANGİ puanın gösterileceği. business tarafındaki ikizinin aynısı;
    eşik de aynı env'den (TRUST_MIN_VERIFIED) okunur ki iki ekran farklı kural uygulamasın."""
    if d.get("count_star_verified", 0) >= settings.trust_min_verified:
        d["display_star"] = d.get("average_star_verified", 0)
        d["display_star_count"] = d.get("count_star_verified", 0)
        d["display_star_source"] = "verified"
    elif d.get("count_star", 0) > 0:
        d["display_star"] = d.get("average_star", 0)
        d["display_star_count"] = d.get("count_star", 0)
        d["display_star_source"] = "unverified"
    else:
        d["display_star"] = None
        d["display_star_count"] = 0
        d["display_star_source"] = "none"
    return d


async def _attach_stats(pool, items: list[dict]) -> list[dict]:
    """Sabit menü dict'lerine OYNAK istatistikleri (menu_stats) bindirir — cache'lenmez,
    her istekte taze. İstatistik satırı olmayan öğe varsayılan 0'larda kalır."""
    if not items:
        return items
    ids = [UUID(str(it["menu_id"])) for it in items]
    smap = await menu_repo.stats_for(pool, ids)
    for it in items:
        s = smap.get(str(it["menu_id"]))
        if s is not None:
            for f in _STAT_FIELDS:
                it[f] = s[f]
        _guven_bindir(it)
    return items


# ---------------------------------------------------------------------------
# food-categories (CACHE'li, statik)
# ---------------------------------------------------------------------------
@router.get("/food-categories", response_model=list[FoodCategoryOut])
async def food_categories(user: CurrentUser = Depends(get_current_user)):
    cached = await cache.get_json(_FOODCAT_KEY)
    if cached is not None:                       # cache HIT
        return cached
    rows = await menu_repo.list_food_categories(get_pool())
    data = [dict(r) for r in rows]
    await cache.set_json(_FOODCAT_KEY, data, _FOODCAT_TTL)
    return data


# ---------------------------------------------------------------------------
# create (menü öğesi ekle)
# ---------------------------------------------------------------------------
@router.post("/menu", status_code=201, response_model=MenuItemOut)
async def create_menu_item(
    body: MenuItemCreate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Menü öğesi ekler. business_id İSTEKTEN DEĞİL token sub'dan gelir."""
    # ZORUNLU: her öğe tanınabilir bir fotoğrafa sahip olmalı (foto + en az bir YOLO kategorisi).
    # Mobil bunu zaten uygular; bu, doğrudan API'ye giden istemcilere karşı sunucu tarafı güvence.
    if not body.food_photo_url:
        raise HTTPException(status_code=422, detail="Fotoğraf zorunlu.")
    if not body.category_ids:
        raise HTTPException(status_code=422, detail="Fotoğrafta tanınabilir bir yemek olmalı (en az bir kategori).")
    pool = get_pool()
    row = await menu_repo.create_menu_item(pool, UUID(user.user_id), **body.model_dump())
    await cache.delete(_menu_key(user.user_id))   # bu işletmenin menü cache'ini düşür
    return (await _attach_stats(pool, [dict(row)]))[0]   # yeni öğe → stats 0'lar


# ---------------------------------------------------------------------------
# list (işletmeye göre — CACHE'li)   — /menu/{id}'DEN ÖNCE
# ---------------------------------------------------------------------------
@router.get("/menu", response_model=list[MenuItemOut])
async def list_menu(
    business_id: UUID = Query(..., description="İşletme id'si"),
    user: CurrentUser = Depends(get_current_user),
    ):
    """Bir işletmenin aktif menüsü. Önce cache; miss ise DB'den çek + cache'e yaz."""
    key = _menu_key(str(business_id))
    pool = get_pool()
    cached = await cache.get_json(key)
    if cached is not None:                        # cache HIT → sabit veri hazır
        return await _attach_stats(pool, cached)  # istatistikleri TAZE bindir
    rows = await menu_repo.list_by_business(pool, business_id)
    data = [_to_json(r) for r in rows]
    await cache.set_json(key, data, _MENU_TTL)    # cache SABİT veriyi tutar (stats yok)
    return await _attach_stats(pool, data)        # yanıta TAZE istatistik ekle


@router.get("/menu/mine", response_model=list[MenuItemOut])
async def list_my_menu(user: CurrentUser = Depends(require_role("business"))):
    """İşletme sahibinin menüsü — PASİFLER DAHİL ("Menüm" ekranı).

    Herkese açık /menu?business_id= yalnız aktifleri döner; sahip onu kullanınca pasife
    aldığı ürün listeden kaybolup geri açılamıyordu. Cache'lenmez: sahip her değişikliği
    hemen görmeli ve bu uç yalnız tek kişinin trafiği."""
    pool = get_pool()
    rows = await menu_repo.list_by_business(pool, UUID(user.user_id), include_inactive=True)
    return await _attach_stats(pool, [_to_json(r) for r in rows])


# ---------------------------------------------------------------------------
# curated (ana sayfa menü rafları)   — /menu/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
async def _business_ids_for_city(city: str, district: "str | None" = None) -> "list[UUID] | None":
    """Şehir aggregator'ı: business servisine 'bu ildeki (ve ilçedeki) id'ler' diye sorar.

    Menü ile işletme AYRI veritabanlarında; menünün şehri/ilçesi işletmeden gelir.
    Cross-DB join yerine id listesi taşınır — projedeki tek bölge birleştirme deseni budur
    (#24 ve #32 de bunu kullanır)."""
    url = f"{settings.business_service_url}/business-api/internal/business-ids"
    params = {"city": city}
    if district:
        params["district"] = district
    async with httpx.AsyncClient(timeout=5) as client:
        # internal uç → paylaşılan token başlığı zorunlu (shared/internal_auth.py)
        resp = await client.get(url, params=params, headers=internal_headers())
        resp.raise_for_status()
        return [UUID(i) for i in resp.json()]


async def _business_ids_nearby(lat: float, lng: float, radius_m: int) -> "list[UUID]":
    """#17 — konum aggregator'ı: yakındaki işletme id'leri (konum business_db'de)."""
    url = f"{settings.business_service_url}/business-api/internal/business-ids-nearby"
    async with httpx.AsyncClient(timeout=5) as client:
        resp = await client.get(
            url, params={"lat": lat, "lng": lng, "radius_m": radius_m},
            headers=internal_headers(),
        )
        resp.raise_for_status()
        return [UUID(i) for i in resp.json()]


# #49 — KADEME KÖPRÜSÜ. Menu servisi konuma erişemez (database-per-service);
# "bu kullanıcının bu işletmede aktif ziyareti var mı" sorusunu business servisi yanıtlar.
_CHECKIN_TTL = 60   # saniye — yalnız POZİTİF yanıt cache'lenir (aşağıdaki nota bak)


async def _active_check_in(user_id: str, business_id: str) -> "dict | None":
    """Kullanıcının bu işletmedeki aktif ziyareti (yoksa None).

    Boolean değil KİMLİK döner: kota (#49) check_in_id üzerinden sayılıyor ve
    "bu yorumu hangi ziyaret yetkilendirdi" denetim izi ancak id ile mümkün.

    ⚠️ HATA DAVRANIŞI — bu fonksiyon EXCEPTION FIRLATIR, sessizce None dönmez.
    Çağıran uç onu yakalar, oyu/yorumu YİNE KAYDEDER ama kademe 0 yazar. İkisi farklı
    karar ve ayrımı bilerek yapıyoruz:
      · yazma      → FAIL-OPEN  : bir servisin kesintisi, kullanıcının yazdığı içeriği
                                   kaybetmeyi haklı çıkarmaz
      · doğrulama  → FAIL-CLOSED: doğrulama bir AYRICALIK İDDİASIDIR. Fail-open olsaydı
                                   saldırı tarifi hazırdı: "internal ucu tıka → her şey
                                   otomatik doğrulanır". Kalkanı devre dışı bırakmanın
                                   yolu, kalkanı zorlamak olamaz.

    CACHE: pozitif yanıt 60 sn tutulur — bir ziyaretle 5 menü öğesi puanlanırken 5 değil
    1 HTTP çağrısı olur. OLUMSUZ yanıt bilerek cache'lenmez: check-in yapıp hemen puan
    veren kullanıcı 60 saniye boyunca "hayır" görmesin.
    """
    key = f"checkin:{user_id}:{business_id}"
    hit = await cache.get_json(key)
    if hit is not None:
        return hit
    url = f"{settings.business_service_url}/business-api/internal/active-check-in"
    async with httpx.AsyncClient(timeout=3) as client:
        resp = await client.get(
            url, params={"user_id": user_id, "business_id": business_id},
            headers=internal_headers(),
        )
        resp.raise_for_status()
    data = resp.json()
    if not data.get("active"):
        return None
    await cache.set_json(key, data, _CHECKIN_TTL)
    return data


async def _kademe_coz(user_id: str, menu_id, item: dict) -> "tuple[int, object]":
    """Bir menü oyu/yorumu için (kademe, check_in_id) döndürür — kota kontrolüyle birlikte.

    Üç aşama: (1) aktif ziyaret var mı, (2) kota dolu mu, (3) hata olursa kademe 0.
    Hiçbir aşamada kullanıcının yazma hakkı elinden alınmaz."""
    try:
        ci = await _active_check_in(user_id, str(item["business_id"]))
    except Exception as e:
        logger.warning("check-in sorgulanamadi (oy dogrulanmadan kaydedilecek): %s", e)
        return 0, None
    if ci is None:
        return 0, None

    # #49 KOTA: tek ziyaretle tüm menüyü puanlamayı keser. Bir masada 5 çeşitten
    # fazla yenmez. Kota dolsa bile oy KAYDEDİLİR, yalnızca doğrulanmaz.
    kullanilan = await menu_repo.checkin_menu_slots(get_pool(), UUID(ci["check_in_id"]))
    if str(menu_id) not in kullanilan and len(kullanilan) >= settings.checkin_menu_quota:
        logger.info("check-in kotasi doldu (%d oge); oy dogrulanmadan kaydedilecek",
                    len(kullanilan))
        return 0, None
    return int(ci.get("level", 1)), UUID(ci["check_in_id"])


@router.get("/menu/curated", response_model=list[MenuItemOut])
async def curated_menu(
    kind: str = Query(pattern="^(best_pp|top_rated|newest)$", description="best_pp | top_rated | newest"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    limit: int = Query(10, ge=1, le=30),
    user: CurrentUser = Depends(get_current_user),
):
    """Ana sayfa menü rafı. city verilirse önce business'tan o ildeki işletme id'leri alınır
    (aggregator), menüler onlarla süzülür; verilmezse tüm iller ('Tümü'). SABİT menü döner,
    oynak menu_stats TAZE bindirilir (menu_statistic dahil)."""
    pool = get_pool()
    business_ids: "list[UUID] | None" = None
    if city:
        try:
            business_ids = await _business_ids_for_city(city)
        except Exception as e:
            logger.warning("business-ids alınamadı (city=%s): %s", city, e)
            return []                              # business erişilemezse boş raf (best-effort)
        if not business_ids:
            return []                              # o ilde işletme yok → boş raf
    rows = await menu_repo.curated(pool, kind, business_ids, limit)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# #2 — yorum faydalılık oyu (KENDİ yorumuna oy YASAK)
# ---------------------------------------------------------------------------
@router.put("/comments/{comment_id}/vote", status_code=204)
async def vote_menu_comment(
    comment_id: UUID,
    body: CommentVoteRequest,
    user: CurrentUser = Depends(OY_LIMITI),
):
    """Yorumu faydalı (+1) / faydasız (-1) işaretler; vote=0 → oyu geri çeker."""
    pool = get_pool()
    row = await menu_repo.get_comment(pool, comment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["sender_id"]) == user.user_id:
        raise HTTPException(status_code=403, detail="Kendi yorumuna oy veremezsin.")

    if body.vote == 0:
        await menu_repo.delete_comment_vote(pool, comment_id, UUID(user.user_id))
    else:
        await menu_repo.upsert_comment_vote(pool, comment_id, UUID(user.user_id), body.vote)


# ---------------------------------------------------------------------------
# #3 — yorumu bildir
# ---------------------------------------------------------------------------
@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def edit_menu_comment(
    comment_id: UUID,
    body: CommentEditRequest,
    user: CurrentUser = Depends(YORUM_LIMITI),
):
    """#22 — Yemek yorumunu düzenler. Yalnızca YAZARI (sahiplik SQL'de).

    Düzenleme sonrası etiketler yeniden hesaplanır (classified=false + event)."""
    row = await menu_repo.edit_comment(
        get_pool(), comment_id, UUID(user.user_id), body.comment, body.photo_urls,
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail="Yorum bulunamadı ya da bu yorum sana ait değil.",
        )

    try:
        await event_bus.publish(
            event_bus.STREAM_COMMENT,
            {
                "source": event_bus.SOURCE_MENU,
                "target_id": str(row["menu_id"]),
                "comment_id": str(comment_id),
                "text": body.comment,
            },
        )
    except Exception as e:
        logger.warning("stream:comment yayınlanamadı (düzenleme yine de kaydedildi): %s", e)

    yanit = dict(row)
    yanit.pop("menu_id", None)      # CommentOut taşımıyor
    return yanit


@router.post("/comments/{comment_id}/report", status_code=204)
async def report_menu_comment(
    comment_id: UUID,
    body: ReportCreate,
    user: CurrentUser = Depends(BILDIRIM_LIMITI),
):
    """Yorumu bildirir. Aynı kullanıcı ikinci kez bildirirse yine 204 (idempotent), sayaç artmaz."""
    pool = get_pool()
    if await menu_repo.get_comment(pool, comment_id) is None:
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    await menu_repo.add_report(pool, comment_id, UUID(user.user_id), body.reason)


# ---------------------------------------------------------------------------
# #24 — zam takibi: bir öğenin fiyat değişimi
# ---------------------------------------------------------------------------
@router.get("/menu/{menu_id}/price-history", response_model=PriceChangeOut)
async def menu_price_change(
    menu_id: UUID,
    days: int = Query(90, ge=1, le=730, description="Kaç günlük pencere (varsayılan 3 ay)"),
    user: CurrentUser = Depends(get_current_user),
):
    """Bu ürün son `days` günde ne kadar zamlandı?

    change_pct None → o pencerede kayıt yok; mobil "zam bilgisi yok" der, UYDURMAZ.
    Fiyatın DÜŞTÜĞÜ de görünür (negatif yüzde) — endeks tek yönlü değil."""
    pool = get_pool()
    if await menu_repo.get_menu_item(pool, menu_id) is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    row = await menu_repo.price_change(pool, menu_id, days)
    eski = row["eski_fiyat"] if row else None
    guncel = row["guncel_fiyat"] if row else None
    yuzde = None
    if eski and guncel is not None and eski > 0:
        yuzde = round(((guncel - eski) / eski) * 100, 1)
    return PriceChangeOut(
        menu_id=menu_id, days=days, old_price=eski, current_price=guncel,
        change_pct=yuzde, change_count=(row["degisim_adet"] if row else 0),
    )


# ---------------------------------------------------------------------------
# #24 — bölgesel fiyat endeksi ("Çankaya'da Adana dürüm ortalaması 185 ₺")
# ---------------------------------------------------------------------------
@router.get("/price-index", response_model=PriceIndexOut)
async def price_index(
    category_id: int = Query(ge=1, description="food_categories.food_id (YOLO kategorisi)"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    district: str | None = Query(None, max_length=80, description="İlçe adı (city ile birlikte)"),
    menu_id: UUID | None = Query(None, description="Verilirse bu öğenin endekse göre farkı da döner"),
    user: CurrentUser = Depends(get_current_user),
):
    """Bir kategorideki fiyatların bölgesel ortalaması + medyanı.

    ⚠️ İlçe bilgisi business_db'de, fiyat menu_db'de → CROSS-DB JOIN YOK. Şehir/ilçe
    verilirse önce Business servisinin internal ucundan o bölgedeki işletme id'leri
    alınır (curated'daki aggregator deseninin aynısı), sorgu o kümeyle sınırlanır."""
    pool = get_pool()
    business_ids: "list[UUID] | None" = None
    if city:
        try:
            business_ids = await _business_ids_for_city(city, district)
        except Exception as e:
            logger.warning("business-ids alınamadı (city=%s district=%s): %s", city, district, e)
            raise HTTPException(status_code=503, detail="Bölge bilgisi şu an alınamıyor.")
        if not business_ids:
            return PriceIndexOut(category_id=category_id, city=city, district=district, count=0)

    row = await menu_repo.regional_price_index(pool, [category_id], business_ids)
    adet = int(row["adet"]) if row else 0
    if adet == 0:
        return PriceIndexOut(category_id=category_id, city=city, district=district, count=0)

    sonuc = PriceIndexOut(
        category_id=category_id, city=city, district=district, count=adet,
        average_price=round(row["ortalama"], 2),
        median_price=round(row["medyan"], 2),
        min_price=row["en_dusuk"], max_price=row["en_yuksek"],
    )
    if menu_id is not None:
        item = await menu_repo.get_menu_item(pool, menu_id)
        if item is not None and sonuc.average_price:
            sonuc.item_price = item["food_price"]
            sonuc.item_diff_pct = round(
                ((item["food_price"] - sonuc.average_price) / sonuc.average_price) * 100, 1
            )
    return sonuc


# ---------------------------------------------------------------------------
# #32 — Haftalık fiyat/performans şampiyonları (CACHE'li; cronjob YOK)
# ---------------------------------------------------------------------------
def _fp_key(city: str | None) -> str:
    """leaderboard:fp:{şehir}:{yıl-hafta} — hafta anahtarın PARÇASI.

    Neden: liste "bu haftanın listesi"dir; hafta değişince eski anahtar kendiliğinden
    kullanılmaz olur ve TTL ile düşer. Zamanlayıcıya (cron) gerek kalmaz."""
    yil, hafta, _ = datetime.now(timezone.utc).isocalendar()
    return f"leaderboard:fp:{city or 'all'}:{yil}-{hafta:02d}"


@router.get("/menu/champions", response_model=list[MenuItemOut])
async def fp_champions(
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    limit: int = Query(10, ge=1, le=30),
    max_price: float | None = Query(None, ge=0, description="Üst fiyat sınırı (ör. 80 ₺ altı öğle yemeği)"),
    user: CurrentUser = Depends(get_current_user),
):
    """Bu haftanın en iyi fiyat/performanslı yemekleri.

    Liste CACHE'ten gelir; yeni bir F/P oyu geldiğinde Rating Worker menu_stats'ı
    yeniden hesaplatır ve o sırada bu cache DÜŞÜRÜLÜR (internal recompute ucunda).
    Yani liste OLAY GÜDÜMLÜ tazelenir — listeyi üreten hiçbir zamanlayıcı yok.

    max_price verilirse cache atlanır (kişiye özel süzgeç; ortak listeyi kirletmemeli)."""
    pool = get_pool()
    if max_price is None:
        cached = await cache.get_json(_fp_key(city))
        if cached is not None:
            return await _attach_stats(pool, cached)

    business_ids: "list[UUID] | None" = None
    if city:
        try:
            business_ids = await _business_ids_for_city(city)
        except Exception as e:
            logger.warning("business-ids alınamadı (city=%s): %s", city, e)
            return []
        if not business_ids:
            return []

    rows = await menu_repo.fp_champions(pool, business_ids, limit, max_price)
    data = [_to_json(r) for r in rows]
    if max_price is None:
        await cache.set_json(_fp_key(city), data, _FP_TTL)
        await _fp_key_kaydet(_fp_key(city))
    return await _attach_stats(pool, data)


async def _fp_key_kaydet(key: str) -> None:
    """Üretilen şampiyon anahtarını bir Redis SET'inde tutar.

    Neden: invalidasyon anında hangi şehirler için liste üretildiğini bilmiyoruz.
    KEYS/SCAN ile desen taraması yerine üretilen anahtarları biriktiriyoruz —
    silme anında tek SMEMBERS + DEL yetiyor (O(n), tarama yok)."""
    client = cache.get_cache()
    if client is None:
        return
    try:
        await client.sadd(_FP_KEYSET, key)
        await client.expire(_FP_KEYSET, _FP_TTL * 2)
    except Exception as e:
        logger.warning("şampiyon anahtar kümesi güncellenemedi: %s", e)


async def _fp_cache_dusur() -> None:
    """Şampiyon listelerinin cache'ini düşürür (yeni F/P oyu işlendiğinde çağrılır)."""
    client = cache.get_cache()
    if client is None:
        return
    try:
        keys = await client.smembers(_FP_KEYSET)
        if keys:
            await client.delete(*keys)
        await client.delete(_FP_KEYSET)
    except Exception as e:
        logger.warning("şampiyon cache düşürülemedi: %s", e)


# ---------------------------------------------------------------------------
# #17 — Fotoğrafla arama: YOLO kategorisi + yakındaki işletmeler
# ---------------------------------------------------------------------------
@router.get("/menu/by-category", response_model=list[MenuItemOut])
async def menu_by_category(
    category_id: int = Query(ge=1, description="YOLO'nun bulduğu kategori (food_categories.food_id)"),
    lat: float | None = Query(None, ge=-90, le=90),
    lng: float | None = Query(None, ge=-180, le=180),
    radius_m: int = Query(5000, ge=1, le=200000),
    limit: int = Query(20, ge=1, le=50),
    max_price: float | None = Query(None, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """"Bu fotoğraftaki yemek nerede iyi yapılıyor?" — YOLO çıktısını ürüne bağlayan uç.

    Akış: mobil fotoğrafı /food-classification'a gönderir → kategori id → burası.
    lat/lng verilirse önce Business servisinin `internal/business-ids-nearby` ucundan
    yakındaki işletmeler alınır (konum orada, kategori burada → cross-DB join YOK),
    sonuç o kümeyle sınırlanır ve PUANA göre sıralanır.

    Konum verilmezse ülke geneli sonuç döner (izin vermeyen kullanıcı boş ekran görmez)."""
    pool = get_pool()
    business_ids: "list[UUID] | None" = None
    if lat is not None and lng is not None:
        try:
            business_ids = await _business_ids_nearby(lat, lng, radius_m)
        except Exception as e:
            logger.warning("nearby business-ids alınamadı: %s", e)
            business_ids = None            # konum çözülemedi → ülke geneline düş (boş ekran değil)
        if business_ids is not None and not business_ids:
            return []

    rows = await menu_repo.by_category(pool, category_id, business_ids, limit, max_price)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# #5 — Toplu okuma (favori listesi için)
# ---------------------------------------------------------------------------
@router.get("/menu/batch", response_model=list[MenuItemOut])
async def menu_batch(
    ids: str = Query(description="Virgülle ayrılmış menü id'leri (en fazla 50)"),
    user: CurrentUser = Depends(get_current_user),
):
    """Verilen id'lerin menü öğelerini TEK sorguda döner (favori listesinin N+1 çözümü)."""
    parcalar = [p.strip() for p in ids.split(",") if p.strip()]
    if not parcalar:
        return []
    if len(parcalar) > 50:
        raise HTTPException(status_code=422, detail="En fazla 50 id gönderilebilir.")
    try:
        uuidler = [UUID(p) for p in parcalar]
    except ValueError:
        raise HTTPException(status_code=422, detail="id listesi geçersiz.")

    pool = get_pool()
    rows = await menu_repo.by_ids(pool, uuidler)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# internal — #3: moderasyon kuyruğu
# ---------------------------------------------------------------------------
@router.get("/internal/user-activity/{user_id}", dependencies=[Depends(require_internal_token)])
async def internal_user_activity(user_id: UUID):
    """IC UC — User Service cagirir (#34). Kullanicinin menu tarafindaki sayaclari."""
    return await menu_repo.user_activity(get_pool(), user_id)


# ---------------------------------------------------------------------------
# internal — #51: çekiliş açılırken Business servisi menu_id'yi doğrular
# ---------------------------------------------------------------------------
@router.get("/internal/menu/{menu_id}/ozet", dependencies=[Depends(require_internal_token)])
async def internal_menu_ozet(menu_id: UUID):
    """İÇ UÇ — Business servisi çağırır (curated'daki `internal/business-ids` deseninin
    ters yönü). Çekiliş açan işletme gerçekten bu ürünün sahibi mi ve ürün hâlâ aktif mi
    sorusunu yanıtlar; cross-DB JOIN yerine tek satırlık id taşınır."""
    row = await menu_repo.get_menu_item(get_pool(), menu_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")
    return {
        "menu_id": str(row["menu_id"]),
        "business_id": str(row["business_id"]),
        "food_name": row["food_name"],
        # #51 — cekilis odulunun gorseli. Bu uc once yalnizca "sahiplik + aktiflik"
        # dogrulamasi icin yazilmisti; odul karti gorselsiz kaliyordu. Fotograf
        # business tarafinda SNAPSHOT'lanir (JOIN degil) — gerekce migration'da.
        "food_photo_url": row["food_photo_url"],
        "active": row["active"],
    }


@router.get("/internal/reports", dependencies=[Depends(require_internal_token)])
async def internal_list_menu_reports(
    status: str = Query("pending", pattern="^(pending|reviewed|removed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """İÇ UÇ — menü yorumu bildirim kuyruğu."""
    rows = await menu_repo.list_reports(get_pool(), status, limit, offset)
    return [
        {
            "report_id": str(r["report_id"]),
            "comment_id": str(r["comment_id"]),
            "reporter_id": str(r["reporter_id"]),
            "menu_id": str(r["menu_id"]),
            "sender_id": str(r["sender_id"]),
            "reason": r["reason"],
            "status": r["status"],
            "comment": r["comment"],
            "comment_status": r["comment_status"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


@router.post(
    "/internal/reports/{report_id}/resolve",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_resolve_menu_report(report_id: UUID, body: ResolveReportRequest):
    """İÇ UÇ — moderasyon kararı ('reviewed' | 'removed'). İdempotent."""
    await menu_repo.resolve_report(get_pool(), report_id, body.status)


# ---------------------------------------------------------------------------
# internal — #18: hesap silindiğinde menü tarafını temizle (Account Worker çağırır)
# ---------------------------------------------------------------------------
@router.delete(
    "/internal/menu/by-owner/{sub_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_delete_menu_by_owner(sub_id: UUID):
    """İÇ UÇ — KVKK silme akışının menu_db ayağı. İDEMPOTENT: kayıt yoksa da 204.

    İşletmenin menüsü silinir; kullanıcının oyları silinir, yorumları anonimleştirilir.
    Silinen öğelerin ve işletmenin menü cache'i de düşürülür."""
    pool = get_pool()
    silinenler = await menu_repo.delete_menu_data(pool, sub_id, ANONIM_KULLANICI)
    anahtarlar = [_menu_key(str(sub_id))] + [_item_key(str(m)) for m in silinenler]
    await cache.delete(*anahtarlar)
    await _fp_cache_dusur()      # şampiyon listesinde silinen öğe kalmasın


# ---------------------------------------------------------------------------
# detail (tek öğe)
# ---------------------------------------------------------------------------
@router.post("/menu/match", response_model=list[MenuMatchOut])
async def match_menu_lines(
    body: MenuMatchRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """#25 — "Menüyü kameraya tut": OCR satırlarını bu işletmenin menüsüyle eşleştirir.

    Mobil kamerayı menüye tutar, ML Kit CİHAZDA metni okur, satırları buraya yollar;
    dönen puanlar menünün üstüne kaplanır (AR benzeri).

    NEDEN GÖRÜNTÜ SUNUCUYA GELMİYOR: (a) gizlilik — fotoğraf cihazda kalıyor,
    (b) maliyet — görsel işlemeyi sunucuya taşımak yeni bir servis demekti,
    (c) hız — cihazda anlık, ağ turu yok.

    Yelp 2026'da benzerini yaptı (Menu Vision) ama onların YEMEK BAZLI PUANI yok,
    sadece popülerlik. Bizde yemek bazlı yıldız + fiyat/performans var → aynı
    özellik bizde daha fazla şey söylüyor.

    ⚠️ EŞLEŞMEYEN SATIR DÖNMEZ. Bulanık eşleştirme bilerek yapılmadı: yanlış eşleşme
    kullanıcıya BAŞKA BİR YEMEĞİN puanını gösterir — sessiz ve yanıltıcı bir hata.
    """
    pool = get_pool()
    rows = await menu_repo.match_names(pool, body.business_id, body.lines)
    if not rows:
        return []

    sonuc = []
    for r in rows:
        d = dict(r)
        ocr = d.pop("ocr_metni")
        skor = d.pop("skor")
        sonuc.append({"ocr_metni": ocr, "skor": skor, "menu": _guven_bindir(_to_json(d))})
    return sonuc


# Kategori kodları (food_categories.food_name, YOLO sınıfı) → kullanıcıya görünen ad.
KATEGORI_ADI = {
    "patates_kizartmasi": "Patates kızartması", "bulgur_pilavi": "Bulgur pilavı", "balik": "Balık",
    "gozleme": "Gözleme", "hamburger": "Hamburger", "iskender": "İskender", "karniyarik": "Karnıyarık",
    "kisir": "Kısır", "kofte": "Köfte", "kumpir": "Kumpir", "kunefe": "Künefe",
    "kuru_fasulye": "Kuru fasulye", "lahmacun": "Lahmacun", "manti": "Mantı", "menemen": "Menemen",
    "mihlama": "Mıhlama", "pide": "Pide", "pirinc_pilav": "Pirinç pilavı", "pizza": "Pizza",
    "sekerpare": "Şekerpare", "tulumba_tatlisi": "Tulumba tatlısı", "yaprak_sarma": "Yaprak sarma",
}


def _kategori_adi(kod: str | None) -> str | None:
    if not kod:
        return None
    return KATEGORI_ADI.get(kod) or kod.replace("_", " ").capitalize()


def _sayi(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def oneri_gerekcesi(r) -> list[str]:
    """Skor bileşenlerinden kısa Türkçe gerekçe maddeleri (deterministik; LLM yazmaz)."""
    g = []
    ad = _kategori_adi(r["kategori_adi"])
    if ad:
        g.append(f"Sevdiğin kategoriden: {ad} (uyum %{round(min(1.0, r['kategori_uyumu']) * 100)})")
    g.append("Bu yemeği henüz denemedin")
    if r["o_oy"]:
        g.append(f"{_sayi(r['o_yildiz'])} yıldız, {r['o_oy']} oy")
    if r["o_fp_oy"]:
        g.append(f"Fiyat/performans {_sayi(r['o_fp'])}")
    if r["yorum_iyi"]:
        g.append(f"{r['yorum_iyi']} olumlu yorum" + (f", {r['yorum_kotu']} şikâyet" if r["yorum_kotu"] else ""))
    if r["yeni_isletme"]:
        g.append("Bu işletmeyi henüz denemedin")
    return g


def _oneriler_json(rows) -> list[dict]:
    """Öneri satırları → menü öğesi + skor + gerekçe (skor kolonları _to_json'da düşer)."""
    return [{**_to_json(r), "skor": round(float(r["skor"]), 3), "gerekce": oneri_gerekcesi(r)} for r in rows]


@router.get("/menu/me/pasaport")
async def gastro_pasaport(user: CurrentUser = Depends(get_current_user)):
    """#31 — damga defteri (kullanıcı seçimi 2026-10-09). Puan ya da yorum = "denedi"."""
    rows = await menu_repo.pasaport(get_pool(), UUID(user.user_id))
    damgalar = [{"food_id": r["food_id"], "kod": r["food_name"], "ad": _kategori_adi(r["food_name"]),
                 "denendi": r["sayi"] > 0, "sayi": r["sayi"],
                 "ilk": r["ilk"].isoformat() if r["ilk"] else None} for r in rows]
    return {"toplam": len(damgalar), "denenen": sum(d["denendi"] for d in damgalar), "damgalar": damgalar}


@router.get("/menu/for-you", response_model=list[OneriOut])
async def recommendations(
    city: str | None = Query(default=None, max_length=2),
    limit: int = Query(10, ge=1, le=30),
    user: CurrentUser = Depends(get_current_user),
):
    """#37 — "Senin için" yemek önerileri (içerik tabanlı).

    Beğendiğin kategorilerde, henüz denemediğin yüksek puanlı yemekler.

    SOĞUK BAŞLANGIÇ: hiç oy vermemiş kullanıcıya öneri ÜRETİLEMEZ (beğendiği kategori
    yok). Boş liste dönüyoruz — rastgele yemek göstermek "kişiselleştirilmiş" demek
    olmazdı ve kullanıcıyı yanıltırdı. Mobil bu durumda curated rafına düşer.

    İşbirlikçi filtreleme neden yapılmadı: repository'deki gerekçeye bak (soğuk
    başlangıç + açıklanabilirlik + maliyet).
    """
    pool = get_pool()
    bids = None
    if city:
        try:
            bids = await _business_ids_for_city(city, None)
        except Exception as e:
            logger.warning("sehir filtresi cozulemedi, ulke geneli: %s", e)
        if bids is not None and not bids:
            return []

    rows = await menu_repo.recommend_for_user(pool, UUID(user.user_id), limit, bids)
    return await _attach_stats(pool, _oneriler_json(rows))


@router.post("/menu/for-you/feedback", status_code=204)
async def oneri_geri_bildirim(body: OneriGeriBildirimIn, user: CurrentUser = Depends(get_current_user)):
    """Chef v2 — öneriye geri bildirim ("Daha çok böyle" / "Bana göre değil" + neden).

    Hem Chef'teki öneri kartı hem "Senin için" rafı bu ucu kullanır. Kullanıcı × yemek tek
    kayıt, son karar geçerli (idempotent). Etkisi bir sonraki öneri isteğinde görülür:
    recommend_for_user sıralamayı istek anında bu tabloya göre yapar (cache yok)."""
    ok = await menu_repo.oneri_geri_bildirim_yaz(
        get_pool(), UUID(user.user_id), body.menu_id, body.tur, body.neden,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Bu yemek bulunamadı ya da artık menüde değil.")


@router.get("/menu/by-diet", response_model=list[MenuItemOut])
async def menu_by_diet(
    tags: str = Query("", description="İSTENEN etiketler (hepsi): vegan,glutensiz"),
    exclude: str = Query("", description="HARİÇ tutulacak etiketler (hiçbiri): findik_iceriyor,deniz_urunu"),
    city: str | None = Query(default=None, max_length=2),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """#11 — Diyet / alerjen filtresi.

    ⚠️ SAĞLIK NOTU (arayüzde de gösterilir): etiketleri İŞLETME girer, biz doğrulamayız.
    Bu bir BEYAN, laboratuvar sonucu değil. Ciddi alerjisi olan kullanıcı işletmeye
    danışmalı. LLM ile menü açıklamasından çıkarım BİLEREK YAPILMADI: "muhtemelen
    glutensiz" diye bir şey yoktur ve yanlış etiket burada tehlikelidir.

    Birden çok etiket VE ile birleşir (`@>`): "vegan,glutensiz" → ikisini birden
    sağlayanlar. VEYA olsaydı, alerjisi olan biri için yanlış cevap dönerdi.

    `exclude` alerjen içindir: "findik_iceriyor" → fındık içeren ürünler DIŞLANIR. Eskiden
    alerjen etiketi de `tags`e gidiyor ve fındık İÇERENLERİ listeliyordu — alerjisi olan
    kullanıcının beklediğinin tam tersi.
    """
    istenen = [e.strip() for e in tags.split(",") if e.strip()]
    haric = [e.strip() for e in exclude.split(",") if e.strip()]
    if not istenen and not haric:
        raise HTTPException(status_code=422, detail="En az bir etiket gerekli.")

    gecersiz = (set(istenen) | set(haric)) - menu_repo.GECERLI_DIYET_ETIKETLERI
    if gecersiz:
        # Sessizce boş liste dönmek DAHA KÖTÜ olurdu: kullanıcı "glutensiz yemek yok"
        # sanırdı, oysa etiketi yanlış yazmıştı.
        raise HTTPException(
            status_code=422,
            detail=f"Geçersiz etiket: {', '.join(sorted(gecersiz))}. "
                   f"Geçerli olanlar: {', '.join(sorted(menu_repo.GECERLI_DIYET_ETIKETLERI))}",
        )

    pool = get_pool()
    bids = None
    if city:
        try:
            bids = await _business_ids_for_city(city, None)
        except Exception as e:
            # Şehir çözümlenemezse ülke geneli döneriz — filtreyi tamamen kaybetmektense
            # daha geniş sonuç vermek yeğdir (kullanıcı sonucu görür, uç çalışır).
            logger.warning("sehir filtresi cozulemedi, ulke geneli donuluyor: %s", e)
        if bids is not None and not bids:
            return []

    rows = await menu_repo.list_by_diet(pool, istenen, limit, offset, bids, exclude=haric)
    return await _attach_stats(pool, [_to_json(r) for r in rows])


_MENU_ANALIZ_HAFTA = 8


@router.get("/menu/{menu_id}/yorum-analizi", response_model=MenuYorumAnaliziOut)
async def menu_yorum_analizi(menu_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """2026-12-01 — Menünün haftalık şikâyet/övgü trendi; ödüllü reklamla 24 saat açılır.

    İşletme `/businesses/{id}/yorum-analizi` ile aynı kurallar: önce menü var mı (404),
    sonra kilit (403 + X-Odul-Gerekli). Kilit `odul:menu_analiz:{sub}:{menu_id}`
    anahtarında; user servisi yazar (SSV/talep), burası okur."""
    pool = get_pool()
    if await menu_repo.get_menu_item(pool, menu_id) is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")
    try:
        bitis = await odul.menu_analiz_bitisi(user.user_id, str(menu_id))
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail="Ödül sistemi şu an kullanılamıyor, biraz sonra tekrar dene.")
    if bitis is None:
        raise HTTPException(
            status_code=403,
            detail="Bu analizi görmek için kısa bir reklam izle.",
            headers={"X-Odul-Gerekli": "menu_analizi"},
        )
    trend = await menu_repo.menu_label_trend(pool, menu_id, _MENU_ANALIZ_HAFTA)
    return MenuYorumAnaliziOut(
        menu_id=menu_id,
        label_trend=[dict(r) for r in trend],
        hafta=_MENU_ANALIZ_HAFTA,
        acik_bitis=bitis,
    )


@router.get("/menu/{menu_id}", response_model=MenuItemOut)
async def get_menu_item(menu_id: UUID, user: CurrentUser = Depends(get_current_user)):
    key = _item_key(str(menu_id))
    pool = get_pool()
    cached = await cache.get_json(key)            # cache-aside: önce cache'e bak
    if cached is not None:                        # HIT → sabit veri hazır
        return (await _attach_stats(pool, [cached]))[0]   # istatistikleri TAZE bindir
    row = await menu_repo.get_menu_item(pool, menu_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")
    data = _to_json(row)
    await cache.set_json(key, data, _ITEM_TTL)    # MISS → SABİT veriyi cache'e yaz (stats yok)
    return (await _attach_stats(pool, [data]))[0] # yanıta TAZE istatistik ekle


# ---------------------------------------------------------------------------
# update (yalnızca sahibi)
# ---------------------------------------------------------------------------
@router.patch("/menu/{menu_id}", response_model=MenuItemOut)
async def update_menu_item(
    menu_id: UUID,
    body: MenuItemUpdate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Kısmi düzenle. Sahiplik: menu.business_id == token sub (yoksa 403)."""
    pool = get_pool()
    current = await menu_repo.get_menu_item(pool, menu_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")
    if str(current["business_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi menünü düzenleyebilirsin.")

    patch = body.model_dump(exclude_unset=True)
    merged = {
        "food_name":        patch.get("food_name",        current["food_name"]),
        "food_description": patch.get("food_description", current["food_description"]),
        "food_price":       patch.get("food_price",       current["food_price"]),
        "food_photo_url":   patch.get("food_photo_url",   current["food_photo_url"]),
        "category_ids":     patch.get("category_ids",     current["category_ids"]),
        "active":           patch.get("active",           current["active"]),
        # #11 — verilmezse mevcut etiketler korunur. Bir düzenlemede unutulan alan
        # yüzünden "glutensiz" işaretinin sessizce kaybolması alerjik kullanıcı için
        # tehlikeli olurdu; repository'de de COALESCE ile ikinci kez korunuyor.
        "diet_tags":        patch.get("diet_tags",        current["diet_tags"]),
    }
    # ZORUNLU: güncelleme sonrası öğe hâlâ tanınabilir bir fotoğrafa sahip olmalı.
    # Birleştirilmiş (merged) sonucu kontrol ederiz; böylece foto/kategoriyi boşaltan bir PATCH engellenir.
    if not merged["food_photo_url"]:
        raise HTTPException(status_code=422, detail="Fotoğraf zorunlu.")
    if not merged["category_ids"]:
        raise HTTPException(status_code=422, detail="Fotoğrafta tanınabilir bir yemek olmalı (en az bir kategori).")
    # #24: fiyat değiştiyse price_history'ye satır düşer (aynı transaction, repo içinde).
    row = await menu_repo.update_menu_item(
        pool, menu_id, **merged, old_price=current["food_price"],
    )
    await cache.delete(_menu_key(user.user_id), _item_key(str(menu_id)))   # liste + öğe cache'i

    # #61 — fiyat eşiği aşacak şekilde değiştiyse, bu öğeye yıldız/yorum bırakmış
    # kullanıcılara push bildirimi. Best-effort: bildirim atılamazsa düzenleme yine kalıcı.
    eski_fiyat = current["food_price"]
    if eski_fiyat and eski_fiyat > 0:
        degisim = (merged["food_price"] - eski_fiyat) / eski_fiyat
        if abs(degisim) >= FIYAT_BILDIRIM_ESIGI:
            try:
                alicilar = await menu_repo.ilgilenen_kullanicilar(pool, menu_id)
                yuzde = round(abs(degisim) * 100)
                yon = "düştü" if degisim < 0 else "arttı"
                for alici in alicilar:
                    await event_bus.publish(
                        event_bus.STREAM_PUSH,
                        {
                            "type": event_bus.EVENT_PUSH_PRICE_CHANGE,
                            "recipient_id": str(alici),
                            "menu_id": str(menu_id),
                            # title/body: worker'ın genel şablonu yerine burada yazılan
                            # bağlamlı metin kullanılır (worker.py'nin kendi deseni).
                            "title": "Fiyat değişti",
                            "body": f"{merged['food_name']} fiyatı %{yuzde} {yon}.",
                        },
                    )
            except Exception as e:
                logger.warning("fiyat degisim bildirimi yayinlanamadi (duzenleme yine de kaydedildi): %s", e)

    return (await _attach_stats(pool, [dict(row)]))[0]   # mevcut istatistikleri de yansıt


# ---------------------------------------------------------------------------
# delete (soft — yalnızca sahibi)
# ---------------------------------------------------------------------------
@router.delete("/menu/{menu_id}")
async def delete_menu_item(
    menu_id: UUID,
    user: CurrentUser = Depends(require_role("business")),
):
    """Menüden kaldır (active=false). Sahiplik: menu.business_id == token sub."""
    pool = get_pool()
    current = await menu_repo.get_menu_item(pool, menu_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")
    if str(current["business_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi menünü silebilirsin.")

    await menu_repo.soft_delete(pool, menu_id)
    await cache.delete(_menu_key(user.user_id), _item_key(str(menu_id)))   # liste + öğe cache'i
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# star (yemeğe yıldız — USER)   — ortalama SENKRON hesaplanmaz (event → Rating Worker)
# ---------------------------------------------------------------------------
@router.post("/menu/{menu_id}/star")
async def rate_menu_item(
    menu_id: UUID,
    body: StarRequest,
    user: CurrentUser = Depends(OY_LIMITI),   # #4: hız sınırı + rol kısıtı (yalnız müşteri)
):
    """Kullanıcı bir yemeğe yıldız verir (0–5). Kullanıcı başına TEK oy (upsert).
    Ortalama burada hesaplanmaz: menu_stars'a yazılır + stream:star'a event bırakılır →
    Rating Worker menu_stats'ı yeniden hesaplar. menu_items cache'i ETKİLENMEZ (oynak veri ayrı)."""
    pool = get_pool()
    item = await menu_repo.get_menu_item(pool, menu_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    # #49 — kademe business servisinden gelir; ulaşılamazsa 0 (fail-closed rozette)
    kademe, check_in_id = await _kademe_coz(user.user_id, menu_id, item)
    kademe = await menu_repo.upsert_star(
        pool, menu_id, UUID(user.user_id), body.star_value,
        level=kademe, check_in_id=check_in_id,
    )

    # Event: {source, target_id} — değeri TAŞIMAZ; worker sahibinden yeniden hesaplar (best-effort).
    try:
        await event_bus.publish(
            event_bus.STREAM_STAR,
            {"source": event_bus.SOURCE_MENU, "target_id": str(menu_id)},
        )
    except Exception as e:
        logger.warning("stream:star yayınlanamadı (yıldız yine de kaydedildi): %s", e)


# ---------------------------------------------------------------------------
# my-star (kullanıcının BU yemeğe verdiği oy)
# ---------------------------------------------------------------------------

    return {"verification_level": kademe}


@router.get("/menu/{menu_id}/my-star", response_model=MyStarOut)
async def get_my_star(menu_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Kullanıcının bu yemeğe verdiği yıldız (yoksa star_value=null). Mobil, sayfayı açınca önceki
    oyu dolu göstermek için çağırır. Sahiplik: sender = token sub (başkasının oyu görülmez)."""
    val = await menu_repo.get_user_star(get_pool(), menu_id, UUID(user.user_id))
    return {"star_value": val}


# ---------------------------------------------------------------------------
# price-performance (yemeğe fiyat/performans — USER)   — ortalama SENKRON hesaplanmaz (event → Rating Worker)
# ---------------------------------------------------------------------------
@router.post("/menu/{menu_id}/price-performance")
async def rate_price_performance(
    menu_id: UUID,
    body: PricePerformanceRequest,
    user: CurrentUser = Depends(OY_LIMITI),   # #4: hız sınırı + rol kısıtı (yalnız müşteri)
):
    """Kullanıcı bir yemeğe fiyat/performans verir (0–10). Kullanıcı başına TEK oy (upsert).
    Ortalama burada hesaplanmaz: price_performance'a yazılır + stream:price'a event bırakılır →
    Rating Worker menu_stats'ı yeniden hesaplar (yıldız ile aynı akış)."""
    pool = get_pool()
    item = await menu_repo.get_menu_item(pool, menu_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    # #49 — F/P de korunuyor: "ucuz ama kötü" iddiası da manipülasyona açık ve
    # #24 bölgesel fiyat endeksini besliyor.
    kademe, check_in_id = await _kademe_coz(user.user_id, menu_id, item)
    kademe = await menu_repo.upsert_price_performance(
        pool, menu_id, UUID(user.user_id), body.price_performance_value,
        level=kademe, check_in_id=check_in_id,
    )

    # Event: {source, target_id} — yıldızla AYNI şablon; worker sahibinden yeniden hesaplar (best-effort).
    try:
        await event_bus.publish(
            event_bus.STREAM_PRICE,
            {"source": event_bus.SOURCE_MENU, "target_id": str(menu_id)},
        )
    except Exception as e:
        logger.warning("stream:price yayınlanamadı (oy yine de kaydedildi): %s", e)


# ---------------------------------------------------------------------------
# my-price-performance (kullanıcının BU yemeğe verdiği fiyat/perf oyu)
# ---------------------------------------------------------------------------

    return {"verification_level": kademe}


@router.get("/menu/{menu_id}/my-price-performance", response_model=MyPricePerformanceOut)
async def get_my_price_performance(menu_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Kullanıcının bu yemeğe verdiği fiyat/performans (yoksa null). Sayfa açılışında önceki oyu
    göstermek için. Sahiplik: sender = token sub."""
    val = await menu_repo.get_user_price_performance(get_pool(), menu_id, UUID(user.user_id))
    return {"price_performance_value": val}


# ---------------------------------------------------------------------------
# yorumlar (yaz / oku / sil) — her giriş yapmış hesap (user + business)
# ---------------------------------------------------------------------------
@router.post("/menu/{menu_id}/comment", status_code=201, response_model=CommentOut)
async def add_menu_comment(
    menu_id: UUID,
    body: CommentCreate,
    user: CurrentUser = Depends(YORUM_LIMITI),   # #4: hız sınırı + rol kısıtı (yalnız müşteri)
    idem: Idem = Depends(idempotent("menu_comment")),   # #44
):
    """Yemeğe yorum yazar — YALNIZCA müşteri (rol: user); işletme yorum atamaz (403). Yıldız/fiyat-
    performansla aynı yetki. count_command (menu_stats) ANINDA +1 + stream:comment'e event bırakılır
    (NLP Worker sonra labels'ı doldurur; best-effort). Etiket/duygu burada HESAPLANMAZ."""
    # #44 — tekrar gönderimde İLK YANIT (bkz. business tarafındaki ikizi).
    if (onceki := await idem.onceki_yanit()) is not None:
        return onceki

    pool = get_pool()
    item = await menu_repo.get_menu_item(pool, menu_id)
    if item is None:
        await idem.birak()
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    kademe, check_in_id = await _kademe_coz(user.user_id, menu_id, item)
    row = await menu_repo.add_comment(
        pool, menu_id, UUID(user.user_id), body.comment,
        level=kademe, check_in_id=check_in_id, photo_urls=body.photo_urls,
    )

    try:
        await event_bus.publish(
            event_bus.STREAM_COMMENT,
            {
                "source": event_bus.SOURCE_MENU,
                "target_id": str(menu_id),
                "comment_id": str(row["comment_id"]),
                "text": body.comment,   # NLP Worker doğrudan sınıflandırsın (ekstra sorgu yok)
            },
        )
    except Exception as e:
        logger.warning("stream:comment yayınlanamadı (yorum yine de kaydedildi): %s", e)

    # #13 — Yemeğin SAHİBİ işletmeye bildirim. Alıcı menu_items.business_id:
    # menü öğesi bir işletmeye ait ve bildirimi alacak olan o.
    try:
        await event_bus.publish(
            event_bus.STREAM_PUSH,
            {
                "type": event_bus.EVENT_PUSH_NEW_COMMENT,
                "recipient_id": str(item["business_id"]),
                "title": "Yemeğinize yorum",
                "body": _bildirim_ozeti(body.comment),
                "menu_id": str(menu_id),
                "comment_id": str(row["comment_id"]),
            },
        )
    except Exception as e:
        logger.warning("stream:push yayınlanamadı (yorum yine de kaydedildi): %s", e)

    yanit = dict(row)
    await idem.kaydet(yanit)
    return yanit


@router.get("/menu/{menu_id}/comments", response_model=list[CommentOut])
async def list_menu_comments(
    menu_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: str = Query("new", pattern="^(new|helpful|trusted)$",
                      description="new = en yeni · helpful = faydalı bulunan (#2)"),
    user: CurrentUser = Depends(get_current_user),
):
    """Yemeğin GÖRÜNÜR yorumları (moderasyonda kaldırılanlar hariç) + faydalılık sayaçları.
    Yazar adı/avatarı MOBİLDE User servisinden sender_id ile çözülür (database-per-service)."""
    rows = await menu_repo.list_comments_v2(
        get_pool(), menu_id, limit, offset, sort=sort, viewer_id=UUID(user.user_id),
    )
    return [dict(r) for r in rows]


@router.delete("/menu/{menu_id}/comments/{comment_id}")
async def delete_menu_comment(
    menu_id: UUID,
    comment_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """Yorumu siler — yalnızca YAZARI (sender == token sub). count_command düşürülür."""
    pool = get_pool()
    row = await menu_repo.get_comment(pool, comment_id)
    if row is None or str(row["menu_id"]) != str(menu_id):
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["sender_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi yorumunu silebilirsin.")

    await menu_repo.delete_comment(pool, comment_id, menu_id)
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# internal — yorum NLP etiketlerini yaz (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/comments/{comment_id}/classify",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def classify_menu_comment_internal(comment_id: UUID, body: ClassifyRequest):
    """İÇ UÇ — NLP Worker çağırır. Yorumu (labels + classified=true) işaretler ve menu_statistic'i
    (8→3: kötü/iyi/belirsiz — eski Menu_Cronjob mantığı) toplar. İdempotent: zaten sınıflandırılmışsa no-op."""
    await menu_repo.classify_comment(get_pool(), comment_id, body.labels)


# ---------------------------------------------------------------------------
# internal — menu_stats yeniden hesapla (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/menu/{menu_id}/recompute-stats",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def recompute_menu_stats(menu_id: UUID):
    """İÇ UÇ — Rating/NLP Worker çağırır (Auth'un /auth/internal deseni gibi; gateway dışarı
    açmaz). menu_stats'ı kaynak tablolardan yeniden üretir. menu_stats cache'siz olduğu için
    menu_items/menü listesi cache'i düşmez → business/menü cache'i oylardan etkilenmez.

    #32: yeni oy istatistiği değiştirdiği için haftalık F/P şampiyon listesi BAYATLAMIŞ
    olabilir → cache düşürülür. Liste böylece OLAY GÜDÜMLÜ tazelenir (bir sonraki isteyen
    taze listeyi üretir); listeyi üreten hiçbir zamanlayıcı (cron) yok."""
    await menu_repo.recompute_stats(get_pool(), menu_id)
    await _fp_cache_dusur()


# ---------------------------------------------------------------------------
# internal — chatbot artık menu_db'ye DOĞRUDAN bağlanmıyor (mimari denetim bulgusu)
#
# Chatbot servisi `chatbot_ro` ile menu_db'yi salt okur sorguluyordu; bu database-
# per-service kuralının ihlaliydi. Aşağıdaki uçlar chatbot'un eski repository'sinin
# YERİNE geçer — sorgu mantığı repository'de olabildiğince BİREBİR korunur, burada
# yalnızca HTTP zarfı var.
# ---------------------------------------------------------------------------
_INTERNAL_FOOD_SORT_PATTERN = "^(cheapest|most_expensive|top_rated|best_fp|most_commented|new|random)$"


@router.get(
    "/internal/foods",
    response_model=list[InternalFoodOut],
    dependencies=[Depends(require_internal_token)],
)
async def internal_list_foods(
    sort: str = Query("top_rated", pattern=_INTERNAL_FOOD_SORT_PATTERN),
    limit: int = Query(5, ge=1, le=50),
    category_id: int | None = Query(None, ge=1),
    business_id: UUID | None = Query(None),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    text: str | None = Query(None, min_length=1, max_length=120, description="Yemek adında ara"),
    ids: str | None = Query(None, description="Virgülle ayrılmış menü id'leri (karşılaştırma)"),
):
    """İÇ UÇ — chatbot'un TÜM yemek tool'larının (en ucuz/en pahalı/en çok puanlı/karşılaştır...)
    dayandığı tek esnek sorgu. Eskiden chatbot_repo'da list_foods + foods_by_ids AYRI iki
    fonksiyondu; burada TEK uçta birleşti — ids verilirse diğer filtrelerle birlikte
    çalışır, chatbot karşılaştırma isteği için ayrı bir çağrıya (N+1) düşmez."""
    uuidler: list[UUID] | None = None
    if ids:
        try:
            uuidler = [UUID(p.strip()) for p in ids.split(",") if p.strip()]
        except ValueError:
            raise HTTPException(status_code=422, detail="ids listesi geçersiz.")
    rows = await menu_repo.list_foods_internal(
        get_pool(), sort=sort, limit=limit, category_id=category_id, business_id=business_id,
        min_price=min_price, max_price=max_price, text=text, ids=uuidler,
    )
    return [dict(r) for r in rows]


@router.get(
    "/internal/categories",
    response_model=list[FoodCategoryOut],
    dependencies=[Depends(require_internal_token)],
)
async def internal_list_categories(
    name: str | None = Query(None, min_length=1, max_length=80, description="Kısmi ad araması"),
):
    """İÇ UÇ — name verilmezse 22 kategorinin tamamı; verilirse en KISA eşleşen adı önce
    döner (chatbot 'pideler' diyebilir, model listenin ilk öğesini alır)."""
    rows = await menu_repo.category_search(get_pool(), name)
    return [dict(r) for r in rows]


@router.get(
    "/internal/categories/{category_id}/business-ids",
    dependencies=[Depends(require_internal_token)],
)
async def internal_business_ids_by_category(
    category_id: int, limit: int = Query(100, ge=1, le=500),
):
    """İÇ UÇ — "Ankara'da pizzacılar" sorusunun ilk adımı: işletmelerin kategorisi YOKTUR,
    kategori menüdeki yemektedir. id'ler burada toplanır; chatbot işletmeleri business
    servisinden ayrıca çeker (cross-DB join yerine id listesi — curated'daki desenin aynısı)."""
    rows = await menu_repo.business_ids_by_category(get_pool(), category_id, limit)
    return [str(r["business_id"]) for r in rows]


@router.get(
    "/internal/users/{user_id}/taste-profile",
    response_model=InternalTasteProfileOut,
    dependencies=[Depends(require_internal_token)],
)
async def internal_user_taste_profile(user_id: UUID):
    """İÇ UÇ — #14 kişiselleştirme: kullanıcının damak profili (beğendiği kategoriler +
    ortalama verdiği puan)."""
    return await menu_repo.user_taste_profile_internal(get_pool(), user_id)


@router.get(
    "/internal/users/{user_id}/tried-foods",
    response_model=list[InternalTriedFoodOut],
    dependencies=[Depends(require_internal_token)],
)
async def internal_user_tried_foods(user_id: UUID, limit: int = Query(10, ge=1, le=50)):
    """İÇ UÇ — kullanıcının puanladığı yemekler (en yüksek puandan başlayarak)."""
    rows = await menu_repo.user_tried_foods_internal(get_pool(), user_id, limit)
    return [dict(r) for r in rows]


@router.get(
    "/internal/users/{user_id}/recommendations",
    response_model=list[InternalRecommendationOut],
    dependencies=[Depends(require_internal_token)],
)
async def internal_user_recommendations(user_id: UUID, limit: int = Query(5, ge=1, le=30)):
    """İÇ UÇ — #37'nin ("Senin için") kullandığı AYNI repository fonksiyonu
    (recommend_for_user): beğenilen kategorilerde henüz denenmemiş yüksek puanlı
    yemekler. Chatbot için AYRI bir sorgu üretilmedi — tek doğruluk kaynağı burası."""
    pool = get_pool()
    rows = await menu_repo.recommend_for_user(pool, user_id, limit, None)
    return await _attach_stats(pool, _oneriler_json(rows))
