"""
Media uçları — /media/*

  POST /media/images   → resim yükle (multipart) → GCS'e koy → { "url": ... } döner
                         [JWT zorunlu]. old_url verilirse ESKİ foto GCS'ten silinir.

Akış (mobil): foto seç → POST /media/images (+ mevcut foto old_url) → dönen url'i
POST/PATCH /businesses'ta profile_photo olarak gönder. Business dosya görmez, sadece URL.

Neden old_url ile silme: kullanıcı fotoğrafını değiştirdiğinde eski dosya bucket'ta
çöp olarak kalmasın diye YENİ yüklendikten sonra eskisi silinir (best-effort).
"""

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from shared.auth_dep import CurrentUser, get_current_user
from shared.internal_auth import require_internal_token

from services.media import gcs
from services.media.config import settings

router = APIRouter(prefix="/media", tags=["media"])
log = logging.getLogger("media")

# İzin verilen görsel tipleri → dosya uzantısı
ALLOWED_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


@router.post("/images")
async def upload_image(
    file: UploadFile = File(...),
    old_url: str | None = Form(default=None),
    user: CurrentUser = Depends(get_current_user),
):
    """Resmi GCS'e yükler ve public URL döner. Varsa eski fotoyu siler."""
    # 1) Tür kontrolü (yalnızca görsel)
    ext = ALLOWED_TYPES.get(file.content_type)
    if ext is None:
        raise HTTPException(status_code=415, detail="Yalnızca JPEG, PNG veya WEBP yüklenebilir.")

    # 2) Oku + boyut kontrolü
    data = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Dosya çok büyük (en fazla {settings.max_upload_mb} MB).")
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="Boş dosya.")

    # 3) Benzersiz obje adı — kullanıcının (sub) klasörü altında
    object_name = f"profile_photos/{user.user_id}/{uuid.uuid4().hex}.{ext}"

    # 4) GCS'e yükle (bloklayıcı → thread'e al)
    try:
        url = await asyncio.to_thread(gcs.upload_image, object_name, data, file.content_type)
    except Exception as e:
        log.error("GCS yükleme hatası: %s", e)
        raise HTTPException(status_code=502, detail="Görsel yüklenemedi, tekrar deneyin.")

    # 5) Eski foto varsa sil (best-effort — silinmezse yeni yükleme yine başarılı)
    #    GÜVENLİK: old_url yalnızca ÇAĞIRANIN KENDİ klasörünü (profile_photos/{sub}/...)
    #    gösteriyorsa silinir — yoksa herhangi bir kullanıcı, başka bir işletmenin/
    #    kullanıcının herkese açık foto URL'ini old_url olarak göndererek onu sildirebilirdi
    #    (delete_by_url yalnızca bucket'a ait olup olmadığına bakıyor, SAHİPLİĞE bakmıyordu).
    if old_url:
        own_prefix = f"profile_photos/{user.user_id}/"
        if own_prefix not in old_url:
            log.warning("old_url baskasina ait gorunuyor, silme atlandi: user=%s", user.user_id)
        else:
            try:
                await asyncio.to_thread(gcs.delete_by_url, old_url)
            except Exception as e:
                log.warning("Eski foto silinemedi (yeni foto yüklendi): %s", e)

    return {"url": url}


# ---------------------------------------------------------------------------
# internal — #18: hesap silindiğinde kimliğin TÜM görsellerini sil (Account Worker çağırır)
# ---------------------------------------------------------------------------
@router.delete(
    "/internal/objects/{sub_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_delete_objects(sub_id: str):
    """İÇ UÇ — KVKK silme akışının medya ayağı: `profile_photos/{sub_id}/` önekindeki
    tüm objeler GCS'ten silinir.

    Meta tablosu GEREKMİYOR: obje adı sahipliği zaten taşıyor (yükleme sırasında
    kullanıcının klasörüne konuyor). İDEMPOTENT: ikinci çağrıda silinecek bir şey
    kalmaz, yine 204 döner.

    GCS erişilemezse 502 → Account Worker işi ACK'lemez, tekrar dener (silme kaybolmaz)."""
    onek = f"profile_photos/{sub_id}/"
    try:
        silinen = await asyncio.to_thread(gcs.delete_prefix, onek)
    except Exception as e:
        log.error("GCS silme hatası (%s): %s", onek, e)
        raise HTTPException(status_code=502, detail="Görseller şu an silinemedi.")
    log.info("Hesap gorselleri silindi: onek=%s adet=%s", onek, silinen)
