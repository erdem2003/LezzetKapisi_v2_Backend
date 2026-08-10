"""
Media servisi — FastAPI uygulaması.

Görsel yükleme (GCS) servisi. Mobil, fotoğrafı buraya multipart gönderir; servis
Google Cloud Storage'a yükleyip URL döner. DB YOK — durum bilgisi tutmaz (stateless).

Çalıştırma (proje kökünden):
    python -m uvicorn services.media.main:app --reload --port 8003
"""

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from services.media import gcs
from services.media.routers.media import router as media_router

app = FastAPI(title="Media Service")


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
