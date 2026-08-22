"""
Kullanıcı uçları — /user-api/users

  POST   /users        → kişiselleştirme (profil oluştur)   [rol: user, sub=user_id]
  GET    /users/me     → kendi profilim (GATE bunu sorar; 404 = kişiselleştirme yok)
  GET    /users/{id}   → herkese açık profil (yorum sahibini göstermek için)
  PATCH  /users/{id}   → profil güncelle                     [yalnızca sahibi: sub==id]

Yetki iki katman: get_current_user/require_role (kimlik+rol) + uçtaki sub==owner (sahiplik).
Kimlik doğrulama AUTH servisindedir; burada yalnızca profil tutulur (şifre görülmez).
Rota sırası önemli: /users/me, /users/{id}'DEN ÖNCE tanımlı (yoksa "me" id sanılır).
"""

import logging
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException

from fastapi import Query

from shared import event_bus
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_auth import require_internal_token
from shared.ratelimit import rate_limit

from services.user.db import get_pool
from services.user.repository import favorites_repo as fr
from services.user.repository import users_repo as ur
from services.user.schemas import (
    FavoriteOut,
    FavoriteRequest,
    IsFavoriteOut,
    UserCreate,
    UserOut,
    UserUpdate,
)

# #4 — favori ekleme de bir yazma yolu: hesap bazlı sınır (rol kısıtı aynı dependency'de).
FAVORI_LIMITI = rate_limit("favorite", limit=60, window_s=300, role="user")

router = APIRouter(prefix="/user-api", tags=["user"])
logger = logging.getLogger("user")


# ---------------------------------------------------------------------------
# create (kişiselleştirme)
# ---------------------------------------------------------------------------
@router.post("/users", status_code=201, response_model=UserOut)
async def create_user(
    body: UserCreate,
    user: CurrentUser = Depends(require_role("user")),
):
    """Profil oluşturur. user_id İSTEKTEN DEĞİL token'daki sub'dan gelir.
    Profil zaten varsa 409 (kişiselleştirme tek kez); kullanıcı adı alınmışsa 409."""
    pool = get_pool()
    try:
        row = await ur.create_user(pool, UUID(user.user_id), **body.model_dump())
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="Bu kullanıcı adı zaten alınmış.")
    if row is None:
        raise HTTPException(status_code=409, detail="Kullanıcı profili zaten oluşturulmuş.")

    # Kişiselleştirme tamamlandı → hoş geldin maili işini kuyruğa bırak (business ile aynı akış).
    # BEST-EFFORT: kuyruk erişilemezse profil oluşturma başarısız SAYILMAZ (mail ikincil).
    # Mail Worker işi tüketip Auth'tan sub_id→email çözer ve maili gönderir.
    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {"type": event_bus.EVENT_MAIL_WELCOME, "sub_id": user.user_id},
        )
    except Exception as e:
        logger.warning("Hoş geldin maili kuyruğa bırakılamadı (profil yine de oluştu): %s", e)

    return dict(row)


# ---------------------------------------------------------------------------
# me (GATE kontrolü)  — {id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
@router.get("/users/me", response_model=UserOut)
async def get_my_user(user: CurrentUser = Depends(get_current_user)):
    """Kendi profilim. 404 → kişiselleştirme YAPILMAMIŞ (mobil GATE bunu görüp
    kişiselleştirme ekranına atar); 200 → yapılmış (feed'e)."""
    row = await ur.get_user_by_id(get_pool(), UUID(user.user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Kullanıcı profili bulunamadı.")
    return dict(row)


# ---------------------------------------------------------------------------
# detail (herkese açık profil — yorum/aktivite sahibini göstermek için)
# ---------------------------------------------------------------------------
@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(user_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Bir kullanıcının herkese açık profili (isim + avatar)."""
    row = await ur.get_user_by_id(get_pool(), user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı.")
    return dict(row)


# ---------------------------------------------------------------------------
# update (yalnızca sahibi)
# ---------------------------------------------------------------------------
@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: UUID,
    body: UserUpdate,
    user: CurrentUser = Depends(require_role("user")),
):
    """Profil güncelle. Sahiplik: token'daki sub, düzenlenen id ile aynı olmalı (yoksa 403)."""
    if str(user_id) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi profilini düzenleyebilirsin.")

    pool = get_pool()
    current = await ur.get_user_by_id(pool, user_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Kullanıcı profili bulunamadı.")

    # Kısmi PATCH: yalnızca gönderilen alanlar mevcudun üzerine yazılır.
    patch = body.model_dump(exclude_unset=True)
    merged = {
        "username":      patch.get("username",      current["username"]),
        "gender":        patch.get("gender",        current["gender"]),
        "profile_photo": patch.get("profile_photo", current["profile_photo"]),
    }
    try:
        row = await ur.update_user(pool, user_id, **merged)
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="Bu kullanıcı adı zaten alınmış.")
    return dict(row)


# ---------------------------------------------------------------------------
# #5 — Favoriler (yalnız role=user). Hedefin DETAYI burada yok, yalnız id'ler:
#      mobil id listesini ilgili servisin /batch ucuna verip tek istekte çözer.
# ---------------------------------------------------------------------------
@router.post("/favorites", status_code=204)
async def add_favorite(
    body: FavoriteRequest,
    user: CurrentUser = Depends(FAVORI_LIMITI),
):
    """Favoriye ekler. Aynı kayıt ikinci kez eklenirse yine 204 (idempotent) —
    mobil kalbi iyimser güncellediği için tekrar isteği hata vermemeli."""
    await fr.add(get_pool(), UUID(user.user_id), body.target_type, body.target_id)


@router.delete("/favorites/{target_type}/{target_id}", status_code=204)
async def remove_favorite(
    target_type: str,
    target_id: UUID,
    user: CurrentUser = Depends(require_role("user")),
):
    """Favoriden çıkarır. Kayıt yoksa da 204 (idempotent)."""
    if target_type not in fr.GECERLI_TIPLER:
        raise HTTPException(status_code=422, detail="target_type 'business' veya 'menu' olmalı.")
    await fr.remove(get_pool(), UUID(user.user_id), target_type, target_id)


@router.get("/favorites", response_model=list[FavoriteOut])
async def list_favorites(
    type: str | None = Query(None, pattern="^(business|menu)$", description="Tür filtresi"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_role("user")),
):
    """Favorilerim (en yeni önce).

    Yalnızca (target_type, target_id) döner — hedefin adı/fotoğrafı BAŞKA servislerin
    verisi ve buradan okunamaz (database-per-service). Mobil, dönen id'leri
    `/business-api/businesses/batch?ids=...` ve `/menu-api/menu/batch?ids=...` uçlarına
    tek istekte sorar (N+1 tuzağının çözümü)."""
    rows = await fr.list_for(get_pool(), UUID(user.user_id), type, limit, offset)
    return [dict(r) for r in rows]


@router.get("/favorites/{target_type}/{target_id}", response_model=IsFavoriteOut)
async def is_favorite(
    target_type: str,
    target_id: UUID,
    user: CurrentUser = Depends(require_role("user")),
):
    """Bu hedef favorimde mi? Detay sayfası açılırken kalbi dolu göstermek için
    (my-star deseninin aynısı: kullanıcıya özel durum ayrı uçtan sorulur)."""
    if target_type not in fr.GECERLI_TIPLER:
        raise HTTPException(status_code=422, detail="target_type 'business' veya 'menu' olmalı.")
    var = await fr.is_favorite(get_pool(), UUID(user.user_id), target_type, target_id)
    return IsFavoriteOut(is_favorite=var)


# ---------------------------------------------------------------------------
# internal — #18: hesap silindiğinde kullanıcı tarafını temizle (Account Worker çağırır)
# ---------------------------------------------------------------------------
@router.delete(
    "/internal/users/{user_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_delete_user(user_id: UUID):
    """İÇ UÇ — KVKK silme akışının user_db ayağı: profil + favoriler silinir.
    İDEMPOTENT: kayıt yoksa da 204 (aynı event iki kez işlenirse hata çıkmaz)."""
    await fr.delete_user_data(get_pool(), user_id)
