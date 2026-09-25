"""
Faz 9 — admin paneli için İÇ uçlar (user_db). Yalnız auth'taki admin toplayıcısı çağırır.
Gerekçe business'taki ikizinde (services/business/routers/admin_internal.py).
"""

from fastapi import APIRouter, Depends, Query

from shared.admin_sayilar import metrik, say
from shared.internal_auth import require_internal_token

from services.user.db import get_pool

router = APIRouter(
    prefix="/user-api/internal/admin",
    tags=["internal-admin"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/ara")
async def ara(q: str = Query(..., min_length=2, max_length=40)) -> list[dict]:
    """Kullanıcı adıyla önek araması (username_lower indeksi)."""
    desen = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = await get_pool().fetch(
        "SELECT user_id, username, profile_photo FROM users "
        "WHERE username_lower LIKE $1 ESCAPE '\\' ORDER BY username LIMIT 20",
        desen,
    )
    return [{"id": str(r["user_id"]), "ad": r["username"], "foto": r["profile_photo"]} for r in rows]


@router.get("/sayilar")
async def sayilar(gun: int = Query(30, ge=1, le=90)) -> dict:
    """F3 — istatistik paneli: profil oluşturmuş kullanıcılar."""
    return {"profil": await metrik(get_pool(), "users", gun)}
