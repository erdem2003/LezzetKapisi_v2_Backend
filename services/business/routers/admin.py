"""
Admin endpoint'leri — /business-api/admin/*  (#57, #58)

Ayrı dosya: normal /business-api/* akışı işletme sahibi/kullanıcı yetkisiyle çalışır,
admin uçları HER ZAMAN require_role("admin") ister (#52'de auth servisinde kurulan
desenin aynısı — shared/auth_dep.py tüm servislerde ortak, business'ta sıfır ek kurulum).

#57 — moderasyon kuyruğu: br.list_reports/br.resolve_report ZATEN VARDI, şu ana kadar
yalnızca require_internal_token korumalı /internal/reports uçlarından erişilebiliyordu
(businesses.py:1439-1474, dışarı kapalı). Burada AYNI fonksiyonlar admin JWT'siyle dışa
açılıyor — internal uçlar servisler-arası/script kullanımı için DOKUNULMADAN kalıyor.

#58 — duygu haritası: label_trend'in (tek işletme, haftaya göre) aynı deseni, tüm
işletmeler + ilçeye göre.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from shared import event_bus
from shared.auth_dep import CurrentUser, require_role

from services.business.db import get_pool
from services.business.repository import businesses_repo as br
from services.business.schemas import ResolveReportRequest

router = APIRouter(prefix="/business-api/admin", tags=["admin"])


@router.get("/reports")
async def list_reports(
    status: str = Query("pending", pattern="^(pending|reviewed|removed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: CurrentUser = Depends(require_role("admin")),
) -> list[dict]:
    """#57 — TÜM işletmelerdeki bildirilmiş yorumlar, tek kuyrukta.

    internal_list_reports (businesses.py:1439) ile birebir aynı gövde — yalnız
    dependency require_internal_token yerine require_role("admin")."""
    rows = await br.list_reports(get_pool(), status, limit, offset)
    return [
        {
            "report_id": str(r["report_id"]),
            "comment_id": str(r["comment_id"]),
            "reporter_id": str(r["reporter_id"]),
            "business_id": str(r["business_id"]),
            "business_name": r["business_name"],
            "sender_id": str(r["sender_id"]),
            "reason": r["reason"],
            "status": r["status"],
            "comment": r["comment"],
            "comment_status": r["comment_status"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


@router.post("/reports/{report_id}/resolve", status_code=204)
async def resolve_report(
    report_id: UUID,
    body: ResolveReportRequest,
    admin: CurrentUser = Depends(require_role("admin")),
) -> None:
    """#57 — moderasyon kararı. 'removed' → yorum GİZLENİR (silinmez: etiket
    sayaçları geriye dönük bozulmasın). İdempotent: karara bağlanmış rapor için
    tekrar çağrılırsa no-op (internal_resolve_report ile aynı davranış)."""
    await br.resolve_report(get_pool(), report_id, body.status)
    # Faz 9: denetim kaydına yorumun yazarı + kısa bağlam — admin kullanıcı detayındaki
    # "Geçmiş" o hesabın yorum kararlarını da gösterebilsin (hedef_id rapor, kişi ayrıntıda).
    ayrinti: dict = {"karar": body.status}
    baglam = await get_pool().fetchrow(
        """
        SELECT c.sender_id, b.business_name, left(c.comment, 40) AS parca
          FROM business_comment_reports r
          JOIN business_comments c USING (comment_id)
          JOIN businesses b ON b.business_id = c.business_id
         WHERE r.report_id = $1
        """,
        report_id,
    )
    if baglam:
        ayrinti.update(kullanici_id=str(baglam["sender_id"]),
                       ozet=f"{baglam['business_name']} · “{baglam['parca']}…”")
    await event_bus.denetim_kaydi(
        admin.user_id, "yorum_sikayeti_" + ("kaldirildi" if body.status == "removed" else "onaylandi"),
        "yorum_sikayeti", str(report_id), ayrinti,
    )


@router.get("/duygu-haritasi")
async def duygu_haritasi(
    sehir: str = Query(..., description="Plaka kodu (\"06\"), şehir adı DEĞİL"),
    gun: int = Query(30, ge=1, le=365),
    admin: CurrentUser = Depends(require_role("admin")),
) -> list[dict]:
    """#58 — seçilen ildeki her ilçenin etiket dağılımı (en çok yorumlu ilçe önce)."""
    rows = await br.duygu_haritasi(get_pool(), sehir, gun)
    return [dict(r) for r in rows]
