"""
İşletme uçları — /business-api/businesses

  POST   /businesses          → kişiselleştirme (profil oluştur)   [rol: business, sub=business_id]
  GET    /businesses/me       → kendi profilim (GATE bunu sorar; 404 = kişiselleştirme yok)
  GET    /businesses?city=..  → ile göre liste
  GET    /businesses/{id}     → işletme detayı (+ count_clicks)
  PATCH  /businesses/{id}     → profil güncelle                      [yalnızca sahibi: sub==id]

Yetki iki katman: get_current_user/require_role (kimlik+rol) + uçtaki sub==owner (sahiplik).
Rota sırası önemli: /businesses/me, /businesses/{id}'DEN ÖNCE tanımlı (yoksa "me" id sanılır).
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared import cache, event_bus
from shared.internal_auth import require_internal_token

from services.business.db import get_pool
from services.business.deps import CurrentUser, get_current_user, require_role
from services.business.repository import businesses_repo as br
from services.business.schemas import (
    BusinessCreate,
    BusinessNearbyOut,
    BusinessOut,
    BusinessUpdate,
    ClassifyRequest,
    CommentCreate,
    CommentOut,
    MyStarOut,
    StarRequest,
)

router = APIRouter(prefix="/business-api", tags=["business"])
logger = logging.getLogger("business")

# --- Cache (yalnızca SABİT profil) + stats bindirme -------------------------
# Profil neredeyse hiç değişmez → cache'lenir, PATCH'te invalidate. Oynak sayaçlar
# (business_stats) ASLA cache'lenmez; her istekte taze bindirilir (menu deseni).
_PROFILE_TTL = 24 * 60 * 60          # emniyet supabı; asıl invalidasyon PATCH'te
_STAT_FIELDS = ("average_star", "total_star", "count_star", "count_comments", "count_clicks", "labels")
_STAT_DEFAULT = {"average_star": 0.0, "total_star": 0.0, "count_star": 0, "count_comments": 0, "count_clicks": 0, "labels": [0] * 8}


def _profile_key(business_id: str) -> str:
    return f"business:profile:{business_id}"


def _profile_to_cache(row) -> dict:
    """SABİT profil satırı → JSON-güvenli dict (datetime→ISO, UUID→str) — cache + yanıt için."""
    d = dict(row)
    d["business_id"] = str(d["business_id"])
    if d.get("created_at") is not None:
        d["created_at"] = d["created_at"].isoformat()
    return d


async def _attach_stats(pool, items: list[dict]) -> list[dict]:
    """Sabit profil dict'lerine OYNAK sayaçları (business_stats) bindirir — cache'lenmez, her
    istekte taze. Stats satırı olmayan işletme varsayılan 0'larda kalır."""
    if not items:
        return items
    ids = [UUID(str(it["business_id"])) for it in items]
    smap = await br.stats_for(pool, ids)
    for it in items:
        s = smap.get(str(it["business_id"]))
        for f in _STAT_FIELDS:
            it[f] = (s[f] if s is not None else _STAT_DEFAULT[f])
    return items


# ---------------------------------------------------------------------------
# create (kişiselleştirme)
# ---------------------------------------------------------------------------
@router.post("/businesses", status_code=201, response_model=BusinessOut)
async def create_business(
    body: BusinessCreate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Profil oluşturur. business_id İSTEKTEN DEĞİL token'daki sub'dan gelir.
    Profil zaten varsa 409 (kişiselleştirme tek kez)."""
    pool = get_pool()
    row = await br.create_business(pool, UUID(user.user_id), **body.model_dump())
    if row is None:
        raise HTTPException(status_code=409, detail="İşletme profili zaten oluşturulmuş.")

    # Kişiselleştirme tamamlandı → hoş geldin maili işini kuyruğa bırak.
    # BEST-EFFORT: kuyruk erişilemezse profil oluşturma başarısız SAYILMAZ (mail ikincil).
    # Mail Worker bu işi tüketip Auth'tan sub_id→email çözecek ve maili gönderecek (sonraki parça).
    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {"type": event_bus.EVENT_MAIL_WELCOME, "sub_id": user.user_id},
        )
    except Exception as e:
        logger.warning("Hoş geldin maili kuyruğa bırakılamadı (profil yine de oluştu): %s", e)

    return (await _attach_stats(pool, [dict(row)]))[0]   # yeni profil → stats 0'lar


# ---------------------------------------------------------------------------
# me (GATE kontrolü)  — {id}'DEN ÖNCE tanımlı olmalı
# Burayada cache atmalıyım.
# ---------------------------------------------------------------------------
@router.get("/businesses/me", response_model=BusinessOut)
async def get_my_business(user: CurrentUser = Depends(get_current_user)):
    """Kendi profilim. 404 → kişiselleştirme YAPILMAMIŞ (mobil GATE bunu görüp
    kişiselleştirme ekranına atar); 200 → yapılmış (feed'e)."""
    pool = get_pool()
    row = await br.get_business_by_id(pool, UUID(user.user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="İşletme profili bulunamadı.")
    # /me bilinçli CACHE'lenMEZ (kişiye özel, ucuz PK lookup) — sadece oynak sayaçları bindir.
    return (await _attach_stats(pool, [dict(row)]))[0]


# ---------------------------------------------------------------------------
# list (ile göre)
# ---------------------------------------------------------------------------
@router.get("/businesses", response_model=list[BusinessOut])
async def list_businesses(
    city: str = Query(min_length=1, max_length=2, description="Plaka kodu, ör. 06"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Bir ildeki işletmeler (en yeni önce, sayfalı)."""
    pool = get_pool()
    rows = await br.list_by_city(pool, city, limit, offset)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# nearby (yakınımdaki — PostGIS)   — /{id}'DEN ÖNCE (çakışma yok: farklı yol)
# ---------------------------------------------------------------------------
@router.get("/nearby", response_model=list[BusinessNearbyOut])
async def nearby(
    lat: float = Query(ge=-90, le=90, description="Enlem (kullanıcının konumu)"),
    lng: float = Query(ge=-180, le=180, description="Boylam (kullanıcının konumu)"),
    radius_m: int = Query(5000, ge=1, le=200000, description="Yarıçap (metre); varsayılan 5 km, en fazla 200 km"),
    limit: int = Query(20, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
):
    """(lat,lng) merkezinin radius_m metre içindeki işletmeler, EN YAKIN önce (mesafe_m ile)."""
    pool = get_pool()
    rows = await br.list_nearby(pool, lat, lng, radius_m, limit)
    return await _attach_stats(pool, [dict(r) for r in rows])   # mesafe_m korunur, stats bindirilir


# ---------------------------------------------------------------------------
# search (isimle arama)   — /businesses/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
@router.get("/businesses/search", response_model=list[BusinessOut])
async def search_businesses(
    q: str = Query(min_length=1, max_length=120, description="İşletme adı (içeren, harf duyarsız)"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    sort: str = Query("name", pattern="^(name|rating|comments)$", description="Sıralama"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Adı q'yu İÇEREN işletmeler + opsiyonel şehir filtresi + sıralama (name|rating|comments)."""
    pool = get_pool()
    rows = await br.search_by_name(pool, q, limit, offset, city=city, sort=sort)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# curated (ana sayfa rafları)   — /businesses/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
@router.get("/businesses/curated", response_model=list[BusinessOut])
async def curated_businesses(
    kind: str = Query(pattern="^(top_rated|most_commented|rising)$", description="Raf türü"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    limit: int = Query(10, ge=1, le=30),
    user: CurrentUser = Depends(get_current_user),
):
    """Ana sayfa rafı: top_rated | most_commented | rising. city verilmezse tüm iller ('Tümü').
    SABİT profil döner; oynak sayaçlar TAZE bindirilir (liste uçlarıyla aynı BusinessOut şekli)."""
    pool = get_pool()
    rows = await br.curated(pool, kind, city, limit)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# internal — bir ildeki işletme id'leri (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# Menü servisinin şehir aggregator'ı çağırır (şehir → id'ler → menü filtresi).
# ---------------------------------------------------------------------------
@router.get("/internal/business-ids", dependencies=[Depends(require_internal_token)])
async def internal_business_ids(city: str = Query(min_length=1, max_length=2, description="Plaka kodu")):
    """İÇ UÇ — bir ildeki tüm işletme id'lerini (UUID str listesi) döner."""
    ids = await br.ids_by_city(get_pool(), city)
    return [str(i) for i in ids]


# ---------------------------------------------------------------------------
# detail (+ tıklama)
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}", response_model=BusinessOut)
async def get_business(
    business_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """İşletme detayı. SABİT profil CACHE'ten gelir (yoksa DB→cache); OYNAK sayaçlar
    business_stats'tan TAZE + her görüntülemede count_clicks artar. Böylece profil cache'i,
    tık/yıldız/yorum/labels değişse de bayatlamaz (yalnızca PATCH invalidate eder)."""
    pool = get_pool()
    key = _profile_key(str(business_id))

    # 1) SABİT profil: cache-aside.
    profile = await cache.get_json(key)
    if profile is None:                                   # cache MISS → DB'den çek + cache'e yaz
        row = await br.get_business_by_id(pool, business_id)
        if row is None:
            raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
        profile = _profile_to_cache(row)
        await cache.set_json(key, profile, _PROFILE_TTL)

    # 2) OYNAK sayaçlar: tıkı say + güncel stats'ı al (cache'siz). Stats yoksa (profil silinmiş) 404.
    stats = await br.click_and_get_stats(pool, business_id)
    if stats is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    merged = dict(profile)
    for f in _STAT_FIELDS:
        merged[f] = stats[f]
    return merged


# ---------------------------------------------------------------------------
# update (yalnızca sahibi)
# ---------------------------------------------------------------------------
@router.patch("/businesses/{business_id}", response_model=BusinessOut)
async def update_business(
    business_id: UUID,
    body: BusinessUpdate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Profil güncelle. Sahiplik: token'daki sub, düzenlenen id ile aynı olmalı (yoksa 403)."""
    if str(business_id) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi işletmeni düzenleyebilirsin.")

    pool = get_pool()
    current = await br.get_business_by_id(pool, business_id)
    if current is None:
        raise HTTPException(status_code=404, detail="İşletme profili bulunamadı.")

    # Kısmi PATCH: yalnızca gönderilen alanlar mevcudun üzerine yazılır.
    patch = body.model_dump(exclude_unset=True)
    merged = {
        "business_name": patch.get("business_name", current["business_name"]),
        "description":   patch.get("description",   current["description"]),
        "city":          patch.get("city",          current["city"]),
        "district":      patch.get("district",      current["district"]),
        "address":       patch.get("address",       current["address"]),
        "latitude":      patch.get("latitude",      current["latitude"]),
        "longitude":     patch.get("longitude",     current["longitude"]),
        "profile_photo": patch.get("profile_photo", current["profile_photo"]),
    }
    row = await br.update_business(pool, business_id, **merged)
    await cache.delete(_profile_key(str(business_id)))   # profil değişti → cache'i düşür
    return (await _attach_stats(pool, [dict(row)]))[0]   # oynak sayaçları yansıt


# ---------------------------------------------------------------------------
# star (işletmeye yıldız — her giriş yapmış hesap)   — ortalama SENKRON hesaplanmaz (event → Rating Worker)
# ---------------------------------------------------------------------------
@router.post("/businesses/{business_id}/star", status_code=204)
async def rate_business(
    business_id: UUID,
    body: StarRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Bir işletmeye yıldız verir (0–5). HEM user HEM business hesabı verebilir (v1 paritesi:
    eski projede rol kısıtı yoktu). Kullanıcı başına TEK oy (upsert). Ortalama burada hesaplanmaz:
    business_stars'a yazılır + stream:star'a event bırakılır → Rating Worker yeniden hesaplar.
    Kendine puan YASAK (işletme kendi sayfasını puanlayamaz → şişirme/istismar engeli)."""
    if str(business_id) == user.user_id:
        raise HTTPException(status_code=403, detail="Kendi işletmene puan veremezsin.")
    pool = get_pool()
    if await br.get_business_by_id(pool, business_id) is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    await br.upsert_star(pool, business_id, UUID(user.user_id), body.star_value)

    # Event: {source, target_id} — değeri TAŞIMAZ; worker sahibinden yeniden hesaplar (best-effort).
    #
    # (my-star ucu aşağıda — kullanıcının kendi oyunu okur.)
    try:
        await event_bus.publish(
            event_bus.STREAM_STAR,
            {"source": event_bus.SOURCE_BUSINESS, "target_id": str(business_id)},
        )
    except Exception as e:
        logger.warning("stream:star yayınlanamadı (yıldız yine de kaydedildi): %s", e)


# ---------------------------------------------------------------------------
# my-star (hesabın BU işletmeye verdiği oy) — her giriş yapmış hesap
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/my-star", response_model=MyStarOut)
async def get_my_star(
    business_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """Hesabın bu işletmeye verdiği yıldız (yoksa star_value=null). Mobil, sayfayı açınca önceki
    oyu dolu göstermek için çağırır. user + business ikisi de sorabilir. Sahiplik: sender = token
    sub (başkasının oyu görülmez)."""
    val = await br.get_user_star(get_pool(), business_id, UUID(user.user_id))
    return {"star_value": val}


# ---------------------------------------------------------------------------
# yorumlar (yaz / oku / sil) — her giriş yapmış hesap (user + business)
# ---------------------------------------------------------------------------
@router.post("/businesses/{business_id}/comment", status_code=201, response_model=CommentOut)
async def add_business_comment(
    business_id: UUID,
    body: CommentCreate,
    user: CurrentUser = Depends(get_current_user),
):
    """İşletmeye yorum yazar. count_comments artırılır + stream:comment'e event bırakılır
    (NLP Worker sonra labels'ı doldurur; best-effort). Ortalama/etiket burada HESAPLANMAZ."""
    pool = get_pool()
    if await br.get_business_by_id(pool, business_id) is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    row = await br.add_comment(pool, business_id, UUID(user.user_id), body.comment)

    try:
        await event_bus.publish(
            event_bus.STREAM_COMMENT,
            {
                "source": event_bus.SOURCE_BUSINESS,
                "target_id": str(business_id),
                "comment_id": str(row["comment_id"]),
                "text": body.comment,   # NLP Worker doğrudan sınıflandırsın (ekstra sorgu yok)
            },
        )
    except Exception as e:
        logger.warning("stream:comment yayınlanamadı (yorum yine de kaydedildi): %s", e)

    return dict(row)


@router.get("/businesses/{business_id}/comments", response_model=list[CommentOut])
async def list_business_comments(
    business_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """İşletmenin yorumları (en yeni önce, sayfalı). Yazar adı/avatarı MOBİLDE User servisinden
    sender_id ile çözülür (database-per-service — burada yalnızca sender_id döner)."""
    rows = await br.list_comments(get_pool(), business_id, limit, offset)
    return [dict(r) for r in rows]


@router.delete("/businesses/{business_id}/comments/{comment_id}")
async def delete_business_comment(
    business_id: UUID,
    comment_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """Yorumu siler — yalnızca YAZARI (sender == token sub). count_comments düşürülür."""
    pool = get_pool()
    row = await br.get_comment(pool, comment_id)
    if row is None or str(row["business_id"]) != str(business_id):
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["sender_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi yorumunu silebilirsin.")

    await br.delete_comment(pool, comment_id, business_id)
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# internal — yorum NLP etiketlerini yaz (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/comments/{comment_id}/classify",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def classify_comment_internal(comment_id: UUID, body: ClassifyRequest):
    """İÇ UÇ — NLP Worker çağırır. Yorumu (labels + classified=true) işaretler ve
    business_stats.labels[8]'e ekler. İdempotent: zaten sınıflandırılmışsa no-op."""
    await br.classify_comment(get_pool(), comment_id, body.labels)


# ---------------------------------------------------------------------------
# internal — businesses yıldız sayaçlarını yeniden hesapla (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/businesses/{business_id}/recompute-stats",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def recompute_business_stats(business_id: UUID):
    """İÇ UÇ — Rating Worker çağırır (menü'deki recompute-stats deseninin aynısı; gateway dışarı
    açmaz). businesses'ın yıldız sayaçlarını business_stars'tan yeniden üretir. YALNIZCA yıldız
    alanlarına dokunur (yorum/labels NLP Worker'ın; count_clicks detay görüntülemenin)."""
    await br.recompute_stats(get_pool(), business_id)
