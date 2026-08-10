"""
Servisler-arası (internal) uçlar — /auth/internal/*

DIŞARIYA AÇILMAZ: Ingress'te yalnızca public uçlar (/auth/register, /login, ...)
yönlendirilir; /auth/internal cluster içi kalır (network policy). İleride ayrıca iç
token ile korunabilir. Amaç: başka servisler (ör. Mail Worker) sub_id → email çözebilsin
(e-postanın tek kaynağı auth_db.credentials olduğu için).
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException

from services.auth.db import get_pool
from services.auth.repository import credentials_repo as cr
from services.auth.schemas import InternalCredentialResponse

router = APIRouter(prefix="/auth/internal", tags=["internal"])


@router.get("/credentials/{credential_id}", response_model=InternalCredentialResponse)
async def get_credential(credential_id: UUID):
    """id ile kimliğin e-postasını (+rol) döner. Yoksa 404."""
    cred = await cr.get_credential_by_id(get_pool(), credential_id)
    if cred is None:
        raise HTTPException(status_code=404, detail="Kimlik bulunamadı.")
    return InternalCredentialResponse(
        id=str(cred["id"]), email=cred["email"], role=cred["role"]
    )
