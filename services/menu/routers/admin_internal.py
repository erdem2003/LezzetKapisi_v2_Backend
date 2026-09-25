"""
Faz 9 — admin paneli için İÇ uçlar (menu_db). Yalnız auth'taki admin toplayıcısı çağırır.
Gerekçe business'taki ikizinde (services/business/routers/admin_internal.py).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared.admin_sayilar import metrik, say
from shared.internal_auth import require_internal_token

from services.menu.db import get_pool

router = APIRouter(
    prefix="/menu-api/internal/admin",
    tags=["internal-admin"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/kullanicilar/ozet")
async def kullanicilar_ozet(ids: str = Query(..., max_length=2000)) -> dict:
    """Admin listesindeki her satırın sayıları (en fazla 30 kimlik; liste zaten 30'la sınırlı)."""
    try:
        kimlikler = [UUID(p.strip()) for p in ids.split(",") if p.strip()][:30]
    except ValueError:
        raise HTTPException(status_code=422, detail="Geçersiz kimlik.")
    return {str(k): await kullanici_ozet(k) for k in kimlikler}


@router.get("/kullanici/{kimlik}/ozet")
async def kullanici_ozet(kimlik: UUID) -> dict:
    r = await get_pool().fetchrow(
        """
        SELECT
          (SELECT count(*) FROM menu_comments WHERE sender_id = $1)                  AS yemek_yorumu,
          (SELECT count(*) FROM menu_comment_reports r
             JOIN menu_comments c USING (comment_id) WHERE c.sender_id = $1)         AS sikayet_toplam,
          (SELECT count(*) FROM menu_comment_reports r
             JOIN menu_comments c USING (comment_id)
            WHERE c.sender_id = $1 AND r.created_at > now() - interval '30 days')    AS sikayet_30g
        """,
        kimlik,
    )
    return dict(r)


@router.get("/sayilar")
async def sayilar(gun: int = Query(30, ge=1, le=90)) -> dict:
    """F3 — istatistik paneli: menu_db'deki etkinlik."""
    pool = get_pool()
    return {
        "yemek": await metrik(pool, "menu_items", gun),
        "yemek_yorumu": await metrik(pool, "menu_comments", gun),
        "yemek_yildizi": await metrik(pool, "menu_stars", gun),
        "bekleyen_sikayet": await say(
            pool, "SELECT count(*) FROM menu_comment_reports WHERE status = 'pending'"),
    }


async def _sikayet_alanlar(pool, gun: int) -> list[dict]:
    rows = await pool.fetch(
        """
        SELECT c.sender_id, count(*) AS sayi
          FROM menu_comment_reports r JOIN menu_comments c USING (comment_id)
         WHERE r.created_at > now() - make_interval(days => $1)
         GROUP BY c.sender_id
         ORDER BY sayi DESC
         LIMIT 200
        """,
        gun,
    )
    return [{"sender_id": str(r["sender_id"]), "sayi": r["sayi"]} for r in rows]


@router.get("/sinyaller")
async def sinyaller(sikayet_gun: int = Query(7, ge=1, le=30)) -> dict:
    """F4 — yemek yorumlarına gelen şikâyetler, yazar başına."""
    return {"sikayet": await _sikayet_alanlar(get_pool(), sikayet_gun)}
