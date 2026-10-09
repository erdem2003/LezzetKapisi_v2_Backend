"""
Media servisi — FastAPI uygulaması.

Görsel yükleme (GCS) servisi. Mobil, fotoğrafı buraya multipart gönderir; servis
Google Cloud Storage'a yükleyip URL döner. DB YOK — durum bilgisi tutmaz (stateless).

Çalıştırma (proje kökünden):
    python -m uvicorn services.media.main:app --reload --port 8003
"""

from shared import izleme
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator

from shared.logging_setup import install_request_id, setup_logging

from services.media import gcs
from services.media.routers.media import router as media_router

# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("media")

app = FastAPI(title="Media Service")
izleme.kur(app, "media")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "media")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# media:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: süreç ayakta mı? (GCS'e bakmaz.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: GCS istemci/kimlik kurulabiliyor mu? (bucket izni gerektirmez)."""
    if gcs.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /media/* uçları (resim yükleme)
app.include_router(media_router)
