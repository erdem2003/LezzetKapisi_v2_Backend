"""
Auth servisi — FastAPI uygulaması.

lifespan: uygulama AÇILIRKEN DB havuzunu açar (init_pool), KAPANIRKEN kapatır
(close_pool). Havuz ilk istekten önce hazır olur (bkz. db.py'deki yarış koşulu notu).

Çalıştırma (proje kökünden):
    python -m uvicorn services.auth.main:app --reload --port 8001
"""

from shared import izleme
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator

from shared.logging_setup import install_request_id, setup_logging
from shared.embedded_workers import gomulu_workerlari_baslat
from shared import cache, event_bus

from services.auth import db
from services.auth.config import settings
from services.auth.routers.admin import router as admin_router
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
    # Hız sınırı sayaçları (login/register/verify) cache Redis'inde tutulur.
    await cache.init_cache(settings.redis_cache_url)
    # Ucretsiz bulut planinda worker tipi yok: GOMULU_WORKERLAR verilirse mail
    # worker'i bu surecin icinde thread olarak doner (bkz. shared/embedded_workers).
    gomulu_workerlari_baslat(os.getenv("GOMULU_WORKERLAR"))
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await cache.close_cache()
    await event_bus.close_queue()
    await db.close_pool()


# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("auth")

app = FastAPI(title="Auth Service", lifespan=lifespan)
izleme.kur(app, "auth")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "auth")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# auth:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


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
# /auth/admin/* — role="admin" zorunlu (#52), dışarıya açık ama require_role ile korunur
app.include_router(admin_router)
