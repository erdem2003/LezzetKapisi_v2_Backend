"""
Servisler-arası (internal) uçlar — /auth/internal/*

DIŞARIYA AÇILMAZ — iki katman:
  1. Gateway /*/internal/* yollarını 404'ler (gateway/nginx.conf)
  2. X-Internal-Token başlığı doğrulanır (shared/internal_auth.py) — gateway'i
     baypas eden çağrılar için

Amaç: başka servisler (ör. Mail Worker) sub_id → email çözebilsin
(e-postanın tek kaynağı auth_db.credentials olduğu için).
"""

from uuid import UUID

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException

from shared import event_bus
from shared.internal_auth import require_internal_token

from services.auth.db import get_pool
from services.auth.repository import admin_repo
from services.auth.repository import credentials_repo as cr
from services.auth.config import settings
from services.auth.repository import refresh_token_repo as rt
from services.auth.schemas import CalisanOlusturRequest, CalisanSifreRequest, InternalCredentialResponse
from services.auth.security import hash_password

log = logging.getLogger("auth")

# Router'ın TAMAMI internal → dependency uç uç değil, router seviyesinde.
# Buraya eklenen her yeni uç otomatik korunur.
router = APIRouter(
    prefix="/auth/internal",
    tags=["internal"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/credentials/{credential_id}", response_model=InternalCredentialResponse)
async def get_credential(credential_id: UUID):
    """id ile kimliğin e-postasını (+rol) döner. Yoksa 404."""
    cred = await cr.get_credential_by_id(get_pool(), credential_id)
    if cred is None:
        raise HTTPException(status_code=404, detail="Kimlik bulunamadı.")
    return InternalCredentialResponse(
        id=str(cred["id"]), email=cred["email"], role=cred["role"]
    )


# ---------------------------------------------------------------------------
# Faz 9 — denetim kaydı. YALNIZ audit worker çağırır (stream:audit → buraya).
# ---------------------------------------------------------------------------
@router.post("/denetim", status_code=204)
async def denetim_yaz(body: dict) -> None:
    """Worker'ın taşıdığı karar. `ayrinti` stream'de JSON metni olarak gelir."""
    import json
    try:
        ayrinti = json.loads(body.get("ayrinti") or "{}")
        await admin_repo.denetim_ekle(
            get_pool(), UUID(body["kayit_id"]), UUID(body["admin_id"]), body["islem"],
            body["hedef_tur"], body["hedef_id"], ayrinti,
        )
    except (KeyError, ValueError) as e:
        # Bozuk iş: 422 → worker kalıcı sayar, tekrar denemez.
        raise HTTPException(status_code=422, detail=f"Eksik/bozuk denetim kaydı: {e}")


# ---------------------------------------------------------------------------
# Faz 10 — işletme çalışan hesapları (yalnız business servisi çağırır)
#
# Yetki kontrolü (bu işletmenin sahibi mi?) business tarafında JWT ile yapılır; burası
# isletme_id'nin gerçekten bir İŞLETME hesabı olduğunu ve silmede çalışanın o işletmeye
# ait olduğunu SQL'de zorlar — iç token sızsa bile başka işletmenin çalışanı silinemez.
# ---------------------------------------------------------------------------
@router.post("/calisan", status_code=201)
async def calisan_olustur(body: CalisanOlusturRequest) -> dict:
    pool = get_pool()
    isletme = await cr.get_credential_by_id(pool, body.isletme_id)
    if isletme is None or isletme["role"] != "business":
        raise HTTPException(status_code=404, detail="İşletme hesabı bulunamadı.")
    sifre_hash = await asyncio.to_thread(hash_password, body.password)
    kimlik = await cr.create_calisan(pool, body.email.lower(), sifre_hash, body.isletme_id)
    if kimlik is None:
        raise HTTPException(status_code=409, detail="Bu e-posta zaten kullanılıyor.")
    return {"id": str(kimlik)}


async def _tokenlari_dusur(kimlik: UUID) -> None:
    """Eldeki access token'ı (≤ token ömrü) da anında geçersiz kılar — Faz 9 askı bayrağı."""
    try:
        await event_bus.aski_isaretle(str(kimlik), settings.access_token_ttl_min * 60)
    except Exception as e:
        log.warning("çalışan token'ı düşürülemedi (en geç token ömründe biter): %s", e)


@router.delete("/calisan/{calisan_id}", status_code=204)
async def calisan_sil(calisan_id: UUID, isletme_id: UUID) -> None:
    """İdempotent: zaten yoksa da 204 (telafi adımı ve yeniden deneme güvenli)."""
    if await cr.delete_calisan(get_pool(), calisan_id, isletme_id):
        await _tokenlari_dusur(calisan_id)


@router.post("/calisan/{calisan_id}/sifre", status_code=204)
async def calisan_sifre_sifirla(calisan_id: UUID, isletme_id: UUID, body: CalisanSifreRequest) -> None:
    """İşletme çalışanın şifresini sıfırlar: yeni geçici şifre, ilk girişte değiştirme zorunlu,
    açık oturumlar (refresh) kapanır. Askı bayrağı KONMAZ: bayrak kimliğe bağlı, çalışan yeni
    şifreyle hemen girse de 15 dk kilitli kalırdı; eski access token en geç ömründe biter."""
    pool = get_pool()
    sifre_hash = await asyncio.to_thread(hash_password, body.password)
    if not await cr.calisan_sifre_sifirla(pool, calisan_id, isletme_id, sifre_hash):
        raise HTTPException(status_code=404, detail="Çalışan bulunamadı.")
    await rt.delete_all_for_subject(pool, calisan_id)
