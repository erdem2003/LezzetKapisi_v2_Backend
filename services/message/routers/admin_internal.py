"""
Faz 9 — admin paneli için İÇ uçlar (message_db). Yalnız auth'taki admin toplayıcısı çağırır.
Gerekçe business'taki ikizinde (services/business/routers/admin_internal.py).

Mesaj METNİ dönmez: admin özetinde yalnız sayılar var (içerik yalnız şikâyet kuyruğunda,
şikâyet edilen mesaj için görünür — mahremiyet).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared.admin_sayilar import metrik, say
from shared.internal_auth import require_internal_token

from services.message.db import get_pool

router = APIRouter(
    prefix="/message-api/internal/admin",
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
          (SELECT count(*) FROM messages WHERE sender_id = $1)                       AS mesaj,
          (SELECT count(*) FROM message_reports r
             JOIN messages m USING (message_id) WHERE m.sender_id = $1)              AS sikayet_toplam,
          (SELECT count(*) FROM message_reports r
             JOIN messages m USING (message_id)
            WHERE m.sender_id = $1 AND r.created_at > now() - interval '30 days')    AS sikayet_30g
        """,
        kimlik,
    )
    return dict(r)


@router.get("/sayilar")
async def sayilar(gun: int = Query(30, ge=1, le=90)) -> dict:
    """F3 — istatistik paneli: message_db'deki etkinlik. Metin yok, yalnız sayılar."""
    pool = get_pool()
    return {
        "mesaj": await metrik(pool, "messages", gun),
        "sohbet": await metrik(pool, "conversations", gun),
        "aktif_sohbet": await say(
            pool, "SELECT count(*) FROM conversations "
                  "WHERE last_message_at >= now() - make_interval(days => $1)", gun),
        "bekleyen_sikayet": await say(
            pool, "SELECT count(*) FROM message_reports WHERE status = 'pending'"),
    }


async def _sikayet_alanlar(pool, gun: int) -> list[dict]:
    rows = await pool.fetch(
        """
        SELECT c.sender_id, count(*) AS sayi
          FROM message_reports r JOIN messages c USING (message_id)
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
    """F4 — mesajlara gelen şikâyetler, gönderen başına."""
    return {"sikayet": await _sikayet_alanlar(get_pool(), sikayet_gun)}
