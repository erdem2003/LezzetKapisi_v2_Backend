"""
Admin endpoint'leri — /auth/admin/*  (#52, #53)

Ayri dosya: normal /auth/* akisi (register/login/refresh) rol farki gozetmeden calisir,
admin uclari ise HER ZAMAN require_role("admin") ister. Karistirmamak icin ayri router.

require_role zaten shared/auth_dep.py'de genel bir dependency — burada yeni bir
yetkilendirme mekanizmasi YOK, var olanin ucuncu rol degeriyle cagrilmasi var.
"""

import logging

import httpx
from fastapi import APIRouter, Depends

from shared import event_bus
from shared.auth_dep import CurrentUser, require_role

from services.auth.config import settings
from services.auth.db import get_pool
from services.auth.repository import credentials_repo
from services.auth.schemas import BroadcastRequest, BroadcastResponse

log = logging.getLogger("auth")

router = APIRouter(prefix="/auth/admin", tags=["admin"])

# #63 — Grafana WebView'ının Android'de panel grid'ini render edememesi (faz5.md #54,
# bilinçli kapsam dışı bırakılmıştı) kullanıcı isteğiyle şimdi çözülüyor: Grafana'nın
# KENDİ dashboard'ındaki (monitoring/grafana/dashboards/lezzet-kapisi.json) AYNI PromQL
# ifadeleri burada tekrar kullanılıyor — yeni bir metrik/sorgu icat edilmedi, yalnızca
# sonucu Compose'un çizebileceği düz JSON'a indirgeniyor.
_PROM_SORGULARI = {
    "p95_gecikme": "histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[1m])) by (le, service))",
    "istek_hizi": "sum(rate(http_requests_total[1m])) by (service)",
    "kuyruk_backlog": "lk_queue_backlog",
    "kuyruk_derinlik": "lk_queue_depth",
    "exporter_calisiyor": "lk_queue_exporter_up",
}


async def _prom_sorgula(client: httpx.AsyncClient, expr: str) -> list[dict]:
    """Tek bir PromQL ifadesini çalıştırır, `result` listesini döner (hata olursa boş liste —
    bir metriğin sorgusu patlarsa panonun geri kalanı yine de gösterilsin)."""
    try:
        resp = await client.get(
            f"{settings.prometheus_url}/api/v1/query", params={"query": expr}, timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            return []
        return data["data"]["result"]
    except Exception as e:
        log.warning("prometheus sorgusu basarisiz (expr=%s): %s", expr, e)
        return []


def _by_label(result: list[dict], label: str) -> dict[str, float]:
    """[{metric:{label:x}, value:[ts, "1.23"]}, ...] -> {x: 1.23}. Etiket yoksa 'toplam' anahtarı kullanılır."""
    cikti: dict[str, float] = {}
    for satir in result:
        anahtar = satir.get("metric", {}).get(label, "toplam")
        try:
            cikti[anahtar] = float(satir["value"][1])
        except (KeyError, IndexError, ValueError):
            continue
    return cikti


@router.get("/ping")
async def ping(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    """Admin rolunun uctan uca calistigini dogrulayan minimal uc.

    Admin olmayan bir JWT ile 403 doner (require_role); token yoksa/gecersizse 401
    (get_current_user, require_role'un icinde zaten cagriliyor).
    """
    return {"status": "ok", "admin_id": admin.user_id}


@router.get("/metrics-ozet")
async def metrics_ozet(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    """#63 — Grafana'nın WebView'de render olamayan panel grid'i yerine, aynı Prometheus
    verisini düz JSON olarak döner; mobil bunu native Compose kartlarıyla çizer.

    Her sorgu BAĞIMSIZ hata yönetir (best-effort) — Prometheus'un tamamı çökmüşse boş
    sözlükler döner, admin ekranı yine açılır (yalnızca "veri yok" gösterir)."""
    async with httpx.AsyncClient() as client:
        p95, hiz, backlog, derinlik, exporter = [
            await _prom_sorgula(client, expr) for expr in _PROM_SORGULARI.values()
        ]

    exporter_ayakta = bool(exporter and float(exporter[0]["value"][1]) == 1.0)

    return {
        "p95_gecikme_ms": {k: round(v * 1000, 1) for k, v in _by_label(p95, "service").items()},
        "istek_hizi_req_sn": {k: round(v, 3) for k, v in _by_label(hiz, "service").items()},
        "kuyruk_backlog": {k: int(v) for k, v in _by_label(backlog, "stream").items()},
        "kuyruk_derinlik": {k: int(v) for k, v in _by_label(derinlik, "stream").items()},
        "exporter_calisiyor": exporter_ayakta,
    }


@router.post("/broadcast", response_model=BroadcastResponse)
async def broadcast(
    body: BroadcastRequest,
    admin: CurrentUser = Depends(require_role("admin")),
) -> BroadcastResponse:
    """#53 — tum/user/business hedefli bildirim yayini.

    Desen businesses.py'deki kampanya yayiniyla BIREBIR ayni (for alici in ...:
    event_bus.publish(STREAM_PUSH, ...)) — yeni bir mekanizma degil, var olanin
    auth_db.credentials'tan role'e gore filtrelenmis bir liste ile tekrar kullanilmasi.
    Yeni servis YOK (RAKIP_ANALIZI.md §5 "Notification Service gereksiz" karari).
    """
    pool = get_pool()
    alicilar = await credentials_repo.list_ids_by_role(pool, body.hedef)

    gonderildi = 0
    for alici in alicilar:
        try:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_ADMIN_DUYURU,
                    "recipient_id": str(alici),
                    "title": body.baslik,
                    "body": body.metin,
                },
            )
            gonderildi += 1
        except Exception as e:
            # best-effort: bir alicinin event'i basarisiz olsa da digerleri devam eder
            log.warning("admin duyurusu yayinlanamadi: alici=%s hata=%s", alici, e)

    log.info(
        "Admin duyurusu: hedef=%s alici=%d yayinlanan=%d",
        body.hedef, len(alicilar), gonderildi,
    )
    return BroadcastResponse(alici_sayisi=gonderildi)
