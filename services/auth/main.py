"""
Auth servisi — FastAPI uygulaması.

lifespan: uygulama AÇILIRKEN DB havuzunu açar (init_pool), KAPANIRKEN kapatır
(close_pool). Havuz ilk istekten önce hazır olur (bkz. db.py'deki yarış koşulu notu).

Çalıştırma (proje kökünden):
    python -m uvicorn services.auth.main:app --reload --port 8001
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from shared import event_bus

from services.auth import db
from services.auth.config import settings
from services.auth.routers.auth import router as auth_router
from services.auth.routers.internal import router as internal_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce havuzu aç ---
    await db.init_pool()
    # Kuyruk (Redis Streams): doğrulama ve hoş geldin mailleri buraya iş bırakılır,
    # Mail Worker gönderir. Bağlantı TEMBEL açılır (init_queue ping atmaz) → kuyruk
    # o an erişilemezse bile servis ayağa kalkar.
    await event_bus.init_queue(settings.redis_queue_url)
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await event_bus.close_queue()
    await db.close_pool()


app = FastAPI(title="Auth Service", lifespan=lifespan)


@app.get("/health")
async def health():
    """Liveness probe: uygulama ayakta mı? (DB'ye bakmaz — süreç yaşıyor mu yeter.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: DB'ye bağlanabiliyor muyuz? K8s trafik göndermeden önce sorar.

    DB cevap vermiyorsa 503 döner → K8s bu pod'a istek yollamaz.
    """
    if await db.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /auth/* endpoint'leri (register, verify, login, refresh, logout)
app.include_router(auth_router)
# /auth/internal/* — servisler-arası (ör. Mail Worker sub_id→email); dışarı açılmaz
app.include_router(internal_router)
