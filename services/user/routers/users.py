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

import asyncio
import logging
from uuid import UUID

import httpx
import asyncpg
from fastapi import APIRouter, Depends, HTTPException

from fastapi import Query

from shared import event_bus
from shared.auth_dep import CurrentUser, get_current_user, get_okuyucu, require_role
from shared.internal_auth import require_internal_token
from shared.internal_token import internal_headers
from shared.ratelimit import rate_limit

from services.user import rozetler
from services.user.repository import collections_repo as col_repo
from services.user.config import settings
from services.user.db import get_pool
from services.user.repository import favorites_repo as fr
from services.user.repository import users_repo as ur
from services.user.schemas import (
    CollectionCreate,
    CollectionDetailOut,
    CollectionItemIn,
    CollectionOut,
    CollectionUpdate,
    ReorderIn,
    UserStatsOut,
    FavoriteOut,
    FavoriteRequest,
    IsFavoriteOut,
    UserCreate,
    UserOut,
    UserSearchOut,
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
@router.get("/users/me/stats", response_model=UserStatsOut)
async def my_stats(user: CurrentUser = Depends(get_current_user)):
    """#34 · #10 — Kullanicinin kendi istatistigi ve rozetleri.

    TOPLAYICI UC: sayaclar business_db ve menu_db'de; User Service onlari goremez
    (database-per-service), internal HTTP ile sorar.

    FAIL-SOFT: bir servis erisilemezse o kaynagin sayaclari 0 kalir ama uc CALISIR
    ve `eksik_kaynak` alaniyla bunu SOYLER. 503 donmek daha "dogru" gorunurdu ama
    profil ekraninin tamamini bir sayac servisi yuzunden karartmak orantisiz —
    ayrica kullanici "verilerim silindi mi?" diye paniklerdi.

    Iki cagri PARALEL: sirali olsaydi gecikme iki katina cikardi ve birbirlerine
    bagimli degiller.
    """
    uid = str(user.user_id)
    eksik: list[str] = []

    async def _cek(ad: str, temel: str) -> dict:
        try:
            async with httpx.AsyncClient(timeout=4) as c:
                r = await c.get(f"{temel}/{ad}-api/internal/user-activity/{uid}",
                                headers=internal_headers())
                r.raise_for_status()
                return r.json()
        except Exception as e:
            logger.warning("%s istatistigi alinamadi: %s", ad, e)
            eksik.append(ad)
            return {}

    isletme, menu = await asyncio.gather(
        _cek("business", settings.business_service_url),
        _cek("menu", settings.menu_service_url),
    )

    # Ortalama verilen puan: iki kaynagin AGIRLIKLI ortalamasi.
    # Duz ortalama alsaydik 1 menu oyu ile 100 isletme oyu esit agirlik tasirdi.
    toplam_oy = isletme.get("oy", 0) + menu.get("oy", 0)
    agirlikli = None
    if toplam_oy:
        toplamlar = 0.0
        for kaynak in (isletme, menu):
            if kaynak.get("ortalama_verilen_puan") is not None:
                toplamlar += kaynak["ortalama_verilen_puan"] * kaynak.get("oy", 0)
        agirlikli = round(toplamlar / toplam_oy, 2)

    veri = {
        "toplam_yorum": isletme.get("yorum", 0) + menu.get("yorum", 0),
        "toplam_oy": toplam_oy,
        "toplam_fiyat_performans": menu.get("fiyat_performans", 0),
        "ortalama_verilen_puan": agirlikli,
        "farkli_ilce": isletme.get("farkli_ilce", 0),
        # #14 — işletme + menü yıldızları (eskiden yalnız işletme; "Değerlendirme" ikisini sayarken).
        "dogrulanmis_oy": isletme.get("dogrulanmis_oy", 0) + menu.get("dogrulanmis_oy", 0),
        "en_cok_puanlanan_kategori": menu.get("en_cok_puanlanan_kategori"),
        "eksik_kaynak": eksik,
    }
    sv, sv_ad = rozetler.seviye(veri)
    veri["seviye"], veri["seviye_adi"] = sv, sv_ad
    veri["rozetler"] = [r.__dict__ for r in rozetler.hesapla(veri)]
    return veri


# ---------------------------------------------------------------------------
# #6 — Paylaşılabilir koleksiyon
#
# Favoriden (#5) farkı ve varlık sebebi: BAŞKASINA GÖSTERİLEBİLİR olması.
# Favori özeldir; koleksiyon paylaşılır. İkinci fark: SIRALI (`position`).
# ---------------------------------------------------------------------------
@router.get("/collections/public", response_model=list[CollectionOut])
async def public_collections(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Keşfet: herkese açık koleksiyonlar."""
    rows = await col_repo.list_public(get_pool(), limit, offset)
    return [dict(r) for r in rows]


@router.get("/collections", response_model=list[CollectionOut])
async def my_collections(user: CurrentUser = Depends(get_current_user)):
    rows = await col_repo.list_own(get_pool(), UUID(user.user_id))
    return [dict(r) for r in rows]


@router.post("/collections", status_code=201, response_model=CollectionOut)
async def create_collection(
    body: CollectionCreate, user: CurrentUser = Depends(get_current_user),
):
    row = await col_repo.create(
        get_pool(), UUID(user.user_id), body.title, body.description, body.is_public,
    )
    return dict(row) | {"item_count": 0}


@router.get("/collections/{collection_id}", response_model=CollectionDetailOut)
async def collection_detail(
    collection_id: UUID, user: CurrentUser = Depends(get_current_user),
):
    """Koleksiyon detayı + öğeleri.

    GİZLİLİK: özel bir koleksiyonu YALNIZCA sahibi görebilir. Başkası isterse 404
    (403 değil): 403 "burada bir şey var ama giremezsin" der ve koleksiyonun
    VARLIĞINI sızdırır — özel bir listenin var olduğunu bilmek bile bilgidir."""
    pool = get_pool()
    row = await col_repo.get(pool, collection_id)
    if row is None or (not row["is_public"] and str(row["owner_id"]) != user.user_id):
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı.")
    ogeler = await col_repo.items(pool, collection_id)
    return dict(row) | {"item_count": len(ogeler), "items": [dict(o) for o in ogeler]}


@router.patch("/collections/{collection_id}", response_model=CollectionOut)
async def update_collection(
    collection_id: UUID, body: CollectionUpdate,
    user: CurrentUser = Depends(get_current_user),
):
    row = await col_repo.update(
        get_pool(), collection_id, UUID(user.user_id),
        body.title, body.description, body.is_public,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı.")
    return dict(row)


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(
    collection_id: UUID, user: CurrentUser = Depends(get_current_user),
):
    if not await col_repo.delete(get_pool(), collection_id, UUID(user.user_id)):
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı.")


@router.post("/collections/{collection_id}/items", status_code=204)
async def add_collection_item(
    collection_id: UUID, body: CollectionItemIn,
    user: CurrentUser = Depends(get_current_user),
):
    """Öğe ekler — İDEMPOTENT (aynı öge iki kez eklenirse notu güncellenir).
    Sahiplik alt sorguda; yarış durumu olmasın."""
    ok = await col_repo.add_item(
        get_pool(), collection_id, UUID(user.user_id),
        body.target_type, body.target_id, body.note,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı.")


@router.delete("/collections/{collection_id}/items/{target_type}/{target_id}", status_code=204)
async def remove_collection_item(
    collection_id: UUID, target_type: str, target_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    if not await col_repo.remove_item(
        get_pool(), collection_id, UUID(user.user_id), target_type, target_id,
    ):
        raise HTTPException(status_code=404, detail="Öğe bulunamadı.")


@router.post("/collections/{collection_id}/reorder", status_code=204)
async def reorder_collection(
    collection_id: UUID, body: ReorderIn,
    user: CurrentUser = Depends(get_current_user),
):
    """Öğeleri yeniden sıralar (tek transaction — yarım kalmış sıralama olmasın)."""
    sira = [(o.target_type, o.target_id, i) for i, o in enumerate(body.items)]
    if not await col_repo.reorder(get_pool(), collection_id, UUID(user.user_id), sira):
        raise HTTPException(status_code=404, detail="Koleksiyon bulunamadı.")


@router.get("/users/search", response_model=list[UserSearchOut])
async def search_users(
    q: str = Query(min_length=2, max_length=40, description="Kullanici adi oneki"),
    limit: int = Query(20, ge=1, le=50),
    user: CurrentUser = Depends(require_role("user")),
):
    """#63 — kullanici adiyla arama (arkadas ekleme ekrani).

    ROTA SIRASI: bu ucun `/users/{user_id}`den ONCE tanimlanmasi zorunlu; aksi halde
    "search" bir UUID sanilir ve 422 doner (bu depoda tekrar eden hata).

    Yalnizca role=user cagirabilir: isletme hesabinin kullanici dizininde gezmesi
    icin bir sebep yok."""
    rows = await ur.search_users(get_pool(), q, UUID(user.user_id), limit)
    return [dict(r) for r in rows]


@router.get("/users/batch")
async def users_batch(
    ids: str = Query(..., max_length=2000),
    user: CurrentUser = Depends(get_okuyucu),
):
    """Birden çok kullanıcının herkese açık özeti (kullanıcı adı + avatar) — tek istekte.

    Test raporu #15: işletme sayfası her yorum yazarını ayrı `/users/{id}` ile çekiyordu
    (N+1; 10 dakikada 28 istek, çoğu 404). Dönen alanlar `/users/{id}` ile aynı herkese
    açık bilgi; yeni bir veri açılmıyor. En fazla 50 id; bulunamayanlar sessizce atlanır
    (işletme hesabı ya da silinmiş hesap) — istemci onları "Kullanıcı" gösterir.

    NOT: `/users/{user_id}`'den ÖNCE tanımlı olmalı, yoksa "batch" UUID sanılıp 422 olur."""
    parcalar = [p.strip() for p in ids.split(",") if p.strip()][:50]
    try:
        uuidler = [UUID(p) for p in parcalar]
    except ValueError:
        raise HTTPException(status_code=422, detail="Geçersiz kullanıcı kimliği.")
    rows = await ur.get_users_by_ids(get_pool(), uuidler)
    return [
        {"user_id": str(r["user_id"]), "username": r["username"], "profile_photo": r["profile_photo"]}
        for r in rows
    ]


@router.get("/users/{user_id}", response_model=UserOut)
async def get_user(user_id: UUID, user: CurrentUser = Depends(get_okuyucu)):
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
        "city":          patch.get("city",          current["city"]),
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
@router.get("/internal/users/batch", dependencies=[Depends(require_internal_token)])
async def internal_users_batch(ids: str = Query(..., max_length=2000)):
    """IC UC — Business servisi cagirir: cekilis kazananlarini isim+fotografla
    gosterebilmek icin (#51). Cross-DB JOIN yerine tek satirlik ozetler tasinir.

    En fazla 50 id: kazanan sayisi (`odul_adet`) zaten kucuk, sinir kotuye kullanima
    karsi. Bulunamayan id sessizce atlanir (hesap silinmis olabilir) — cagiran taraf
    eksik profili ham UUID ile gosterir."""
    parcalar = [p.strip() for p in ids.split(",") if p.strip()][:50]
    try:
        uuidler = [UUID(p) for p in parcalar]
    except ValueError:
        raise HTTPException(status_code=422, detail="Gecersiz kullanici kimligi.")
    rows = await ur.get_users_by_ids(get_pool(), uuidler)
    return [
        {
            "user_id": str(r["user_id"]),
            "username": r["username"],
            "profile_photo": r["profile_photo"],
        }
        for r in rows
    ]


@router.delete(
    "/internal/users/{user_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_delete_user(user_id: UUID):
    """İÇ UÇ — KVKK silme akışının user_db ayağı: profil + favoriler silinir.
    İDEMPOTENT: kayıt yoksa da 204 (aynı event iki kez işlenirse hata çıkmaz)."""
    await fr.delete_user_data(get_pool(), user_id)
