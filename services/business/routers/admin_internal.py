"""
Faz 9 — admin paneli için İÇ uçlar (business_db). Yalnız auth'taki admin toplayıcısı çağırır.

Neden ayrı dosya: router seviyesinde `require_internal_token` → buraya eklenen her uç
otomatik korunur; gateway/Vercel `/*/internal/*` yollarını zaten dışarı kapatıyor.
Cross-DB JOIN yok: auth yalnız kimlik tutar, sayılar kendi veritabanından gelir.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared.admin_sayilar import metrik, say
from shared.internal_auth import require_internal_token

from services.business.db import get_pool

router = APIRouter(
    prefix="/business-api/internal/admin",
    tags=["internal-admin"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/ara")
async def ara(q: str = Query(..., min_length=2, max_length=60)) -> list[dict]:
    """İşletme adıyla önek araması (admin kullanıcı arama ekranı)."""
    desen = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = await get_pool().fetch(
        "SELECT business_id, business_name FROM businesses "
        "WHERE business_name_lower LIKE $1 ESCAPE '\\' ORDER BY business_name LIMIT 20",
        desen,
    )
    return [{"id": str(r["business_id"]), "ad": r["business_name"]} for r in rows]


@router.get("/adlar")
async def adlar(ids: str = Query(..., max_length=2000)) -> list[dict]:
    """Kimlik listesi → işletme adı (admin arama sonucunda e-postayla bulunan işletmeler için)."""
    try:
        kimlikler = [UUID(p.strip()) for p in ids.split(",") if p.strip()][:50]
    except ValueError:
        raise HTTPException(status_code=422, detail="Geçersiz kimlik.")
    rows = await get_pool().fetch(
        "SELECT business_id, business_name FROM businesses WHERE business_id = ANY($1::uuid[])",
        kimlikler,
    )
    return [{"id": str(r["business_id"]), "ad": r["business_name"]} for r in rows]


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
    """Bir hesabın business_db'deki izi: yazdığı yorumlar, verdiği yıldızlar, yorumlarına
    gelen şikâyetler; işletme hesabıysa işletmesinin adı ve aldığı yorum sayısı."""
    r = await get_pool().fetchrow(
        """
        SELECT
          (SELECT count(*) FROM business_comments WHERE sender_id = $1)              AS yorum,
          (SELECT count(*) FROM business_stars    WHERE sender_id = $1)              AS yildiz,
          (SELECT count(*) FROM business_comment_reports r
             JOIN business_comments c USING (comment_id) WHERE c.sender_id = $1)     AS sikayet_toplam,
          (SELECT count(*) FROM business_comment_reports r
             JOIN business_comments c USING (comment_id)
            WHERE c.sender_id = $1 AND r.created_at > now() - interval '30 days')    AS sikayet_30g,
          (SELECT business_name FROM businesses WHERE business_id = $1)              AS isletme_adi,
          (SELECT count(*) FROM business_comments WHERE business_id = $1)            AS isletme_aldigi_yorum
        """,
        kimlik,
    )
    return dict(r)


@router.get("/sayilar")
async def sayilar(gun: int = Query(30, ge=1, le=90)) -> dict:
    """F3 — istatistik paneli: business_db'deki etkinlik (toplam + dönem + günlük seri)."""
    pool = get_pool()
    return {
        "isletme": await metrik(pool, "businesses", gun),
        "yorum": await metrik(pool, "business_comments", gun),
        "yildiz": await metrik(pool, "business_stars", gun),
        "check_in": await metrik(pool, "check_ins", gun),
        "cekilis_acik": await say(pool, "SELECT count(*) FROM cekilisler WHERE durum = 'katilima_acik'"),
        "cekilis_cekildi": await say(pool, "SELECT count(*) FROM cekilisler WHERE durum = 'cekildi'"),
        "cekilis_acik_katilim": await say(
            pool, "SELECT count(*) FROM cekilis_katilimlar k JOIN cekilisler c USING (cekilis_id) "
                  "WHERE c.durum = 'katilima_acik'"),
        "bekleyen_sikayet": await say(
            pool, "SELECT count(*) FROM business_comment_reports WHERE status = 'pending'"),
    }


async def _sikayet_alanlar(pool, gun: int) -> list[dict]:
    rows = await pool.fetch(
        """
        SELECT c.sender_id, count(*) AS sayi
          FROM business_comment_reports r JOIN business_comments c USING (comment_id)
         WHERE r.created_at > now() - make_interval(days => $1)
         GROUP BY c.sender_id
         ORDER BY sayi DESC
         LIMIT 200
        """,
        gun,
    )
    return [{"sender_id": str(r["sender_id"]), "sayi": r["sayi"]} for r in rows]


@router.get("/sinyaller")
async def sinyaller(
    sikayet_gun: int = Query(7, ge=1, le=30),
    yildiz_esik: int = Query(10, ge=1),
    yildiz_kat: float = Query(3.0, ge=1),
) -> dict:
    """F4 — şüpheli etkinlik için ham sinyaller; kuralın kararı auth'ta verilir.

    Yıldız bombardımanı: son 24 saatte ≤1 yıldız sayısı eşiği aşan VE önceki 30 günün günlük
    ortalamasının `yildiz_kat` katı olan işletmeler (yeni açılan, zaten az puan alan işletme
    doğal olarak yakalanmasın diye iki koşul birlikte). Oy güncellemesi de sayılır (updated_at).
    """
    pool = get_pool()
    bombardiman = await pool.fetch(
        """
        WITH son AS (
            SELECT business_id, count(*) AS n FROM business_stars
             WHERE star_value <= 1 AND updated_at > now() - interval '24 hours'
             GROUP BY business_id HAVING count(*) >= $1
        ), onceki AS (
            SELECT business_id, count(*) / 30.0 AS ort FROM business_stars
             WHERE star_value <= 1
               AND updated_at >  now() - interval '31 days'
               AND updated_at <= now() - interval '24 hours'
               AND business_id IN (SELECT business_id FROM son)
             GROUP BY business_id
        )
        SELECT s.business_id, b.business_name, s.n, COALESCE(o.ort, 0) AS ort
          FROM son s JOIN businesses b USING (business_id)
          LEFT JOIN onceki o USING (business_id)
         WHERE s.n >= $2 * COALESCE(o.ort, 0)
        """,
        yildiz_esik, yildiz_kat,
    )
    cekilisler = await pool.fetch(
        """
        SELECT c.cekilis_id, c.odul_adi, b.business_name,
               array_agg(k.user_id) AS katilimcilar
          FROM cekilisler c
          JOIN businesses b USING (business_id)
          JOIN cekilis_katilimlar k USING (cekilis_id)
         WHERE c.durum = 'katilima_acik'
         GROUP BY c.cekilis_id, c.odul_adi, b.business_name
         HAVING count(*) >= 2
         LIMIT 50
        """
    )
    return {
        "yildiz_bombardimani": [
            {"business_id": str(r["business_id"]), "ad": r["business_name"],
             "dusuk_24s": r["n"], "gunluk_ort": round(float(r["ort"]), 2)}
            for r in bombardiman
        ],
        "sikayet": await _sikayet_alanlar(pool, sikayet_gun),
        "cekilis": [
            {"cekilis_id": str(r["cekilis_id"]), "odul": r["odul_adi"], "isletme": r["business_name"],
             "katilimcilar": [str(u) for u in r["katilimcilar"]]}
            for r in cekilisler
        ],
    }
