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
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from shared import cache, event_bus
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_auth import internal_headers, require_internal_token

from services.menu.config import settings
from services.menu.db import get_pool
from services.menu.repository import menu_repo
from services.menu.schemas import (
    ClassifyRequest,
    CommentCreate,
    CommentOut,
    FoodCategoryOut,
    MenuItemCreate,
    MenuItemOut,
    MenuItemUpdate,
    MyPricePerformanceOut,
    MyStarOut,
    PricePerformanceRequest,
    StarRequest,
)

router = APIRouter(prefix="/menu-api", tags=["menu"])
logger = logging.getLogger("menu")

# --- Cache anahtarları + TTL ---
_MENU_TTL = 24 * 60 * 60          # menü listesi: write'ta invalidate ediliyor, TTL emniyet supabı
_ITEM_TTL = 24 * 60 * 60          # tek öğe detayı: menü ile aynı (statik veri)
_FOODCAT_TTL = 7 * 24 * 60 * 60   # kategoriler: neredeyse hiç değişmez (statik)
_FOODCAT_KEY = "menu:food-categories"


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
)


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


# ---------------------------------------------------------------------------
# curated (ana sayfa menü rafları)   — /menu/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
async def _business_ids_for_city(city: str) -> "list[UUID] | None":
    """Şehir aggregator'ı: business servisine 'bu ildeki id'ler' diye sorar. Hata → None DEĞİL,
    çağıran 'boş liste' anlamalı → burada [] dönüp router boş yanıt verir. İl işletmesizse [] döner."""
    url = f"{settings.business_service_url}/business-api/internal/business-ids"
    async with httpx.AsyncClient(timeout=5) as client:
        # internal uç → paylaşılan token başlığı zorunlu (shared/internal_auth.py)
        resp = await client.get(url, params={"city": city}, headers=internal_headers())
        resp.raise_for_status()
        return [UUID(i) for i in resp.json()]


@router.get("/menu/curated", response_model=list[MenuItemOut])
async def curated_menu(
    kind: str = Query(pattern="^(best_pp|top_rated)$", description="best_pp | top_rated"),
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
# detail (tek öğe)
# ---------------------------------------------------------------------------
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
    }
    # ZORUNLU: güncelleme sonrası öğe hâlâ tanınabilir bir fotoğrafa sahip olmalı.
    # Birleştirilmiş (merged) sonucu kontrol ederiz; böylece foto/kategoriyi boşaltan bir PATCH engellenir.
    if not merged["food_photo_url"]:
        raise HTTPException(status_code=422, detail="Fotoğraf zorunlu.")
    if not merged["category_ids"]:
        raise HTTPException(status_code=422, detail="Fotoğrafta tanınabilir bir yemek olmalı (en az bir kategori).")
    row = await menu_repo.update_menu_item(pool, menu_id, **merged)
    await cache.delete(_menu_key(user.user_id), _item_key(str(menu_id)))   # liste + öğe cache'i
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
@router.post("/menu/{menu_id}/star", status_code=204)
async def rate_menu_item(
    menu_id: UUID,
    body: StarRequest,
    user: CurrentUser = Depends(require_role("user")),
):
    """Kullanıcı bir yemeğe yıldız verir (0–5). Kullanıcı başına TEK oy (upsert).
    Ortalama burada hesaplanmaz: menu_stars'a yazılır + stream:star'a event bırakılır →
    Rating Worker menu_stats'ı yeniden hesaplar. menu_items cache'i ETKİLENMEZ (oynak veri ayrı)."""
    pool = get_pool()
    if await menu_repo.get_menu_item(pool, menu_id) is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    await menu_repo.upsert_star(pool, menu_id, UUID(user.user_id), body.star_value)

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
@router.get("/menu/{menu_id}/my-star", response_model=MyStarOut)
async def get_my_star(menu_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Kullanıcının bu yemeğe verdiği yıldız (yoksa star_value=null). Mobil, sayfayı açınca önceki
    oyu dolu göstermek için çağırır. Sahiplik: sender = token sub (başkasının oyu görülmez)."""
    val = await menu_repo.get_user_star(get_pool(), menu_id, UUID(user.user_id))
    return {"star_value": val}


# ---------------------------------------------------------------------------
# price-performance (yemeğe fiyat/performans — USER)   — ortalama SENKRON hesaplanmaz (event → Rating Worker)
# ---------------------------------------------------------------------------
@router.post("/menu/{menu_id}/price-performance", status_code=204)
async def rate_price_performance(
    menu_id: UUID,
    body: PricePerformanceRequest,
    user: CurrentUser = Depends(require_role("user")),
):
    """Kullanıcı bir yemeğe fiyat/performans verir (0–10). Kullanıcı başına TEK oy (upsert).
    Ortalama burada hesaplanmaz: price_performance'a yazılır + stream:price'a event bırakılır →
    Rating Worker menu_stats'ı yeniden hesaplar (yıldız ile aynı akış)."""
    pool = get_pool()
    if await menu_repo.get_menu_item(pool, menu_id) is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    await menu_repo.upsert_price_performance(pool, menu_id, UUID(user.user_id), body.price_performance_value)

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
    user: CurrentUser = Depends(require_role("user")),
):
    """Yemeğe yorum yazar — YALNIZCA müşteri (rol: user); işletme yorum atamaz (403). Yıldız/fiyat-
    performansla aynı yetki. count_command (menu_stats) ANINDA +1 + stream:comment'e event bırakılır
    (NLP Worker sonra labels'ı doldurur; best-effort). Etiket/duygu burada HESAPLANMAZ."""
    pool = get_pool()
    if await menu_repo.get_menu_item(pool, menu_id) is None:
        raise HTTPException(status_code=404, detail="Menü öğesi bulunamadı.")

    row = await menu_repo.add_comment(pool, menu_id, UUID(user.user_id), body.comment)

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

    return dict(row)


@router.get("/menu/{menu_id}/comments", response_model=list[CommentOut])
async def list_menu_comments(
    menu_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Yemeğin yorumları (en yeni önce, sayfalı). Yazar adı/avatarı MOBİLDE User servisinden
    sender_id ile çözülür (database-per-service — burada yalnızca sender_id döner)."""
    rows = await menu_repo.list_comments(get_pool(), menu_id, limit, offset)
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
    menu_items/menü listesi cache'i düşmez → business/menü cache'i oylardan etkilenmez."""
    await menu_repo.recompute_stats(get_pool(), menu_id)
