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
    if old_url:
        try:
            await asyncio.to_thread(gcs.delete_by_url, old_url)
        except Exception as e:
            log.warning("Eski foto silinemedi (yeni foto yüklendi): %s", e)

    return {"url": url}
