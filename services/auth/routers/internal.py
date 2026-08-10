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

from fastapi import APIRouter, Depends, HTTPException

from shared.internal_auth import require_internal_token

from services.auth.db import get_pool
from services.auth.repository import credentials_repo as cr
from services.auth.schemas import InternalCredentialResponse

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
