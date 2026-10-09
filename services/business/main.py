"""
Business servisi — FastAPI uygulaması (Dilim 0: iskelet).

Dilim 1: sağlık uçları (/health, /ready) + işletme CRUD (/business-api/*) ve JWT
doğrulama (get_current_user). Sonraki dilimlerde: arama, nearby (PostGIS), yıldız
ve yorum uçları eklenecek.

lifespan: uygulama AÇILIRKEN business_db havuzunu açar (init_pool), KAPANIRKEN
kapatır (close_pool). Havuz ilk istekten önce hazır olur (bkz. db.py yarış koşulu notu).

Çalıştırma (proje kökünden):
    python -m uvicorn services.business.main:app --reload --port 8002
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

from services.business import db
from services.business.config import settings
from services.business.routers.admin_internal import router as admin_internal_router
from services.business.routers.admin import router as admin_router
from services.business.routers.businesses import router as businesses_router
from services.business.routers.cekilis import router as cekilis_router
from services.business.routers.chef_ic import router as chef_ic_router
from services.business.routers.doluluk import router as doluluk_router
from services.business.routers.rezervasyon import router as rezervasyon_router
from services.business.routers.geo import router as geo_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce DB havuzunu, kuyruk ve cache bağlantısını hazırla ---
    await db.init_pool()
    await event_bus.init_queue(settings.redis_queue_url)   # stream:mail'e iş bırakmak için
    await cache.init_cache(settings.redis_cache_url)       # geo gibi statik veriyi cache'lemek için
    # Ucretsiz bulut planinda worker tipi yok (bkz. shared/embedded_workers).
    gomulu_workerlari_baslat(os.getenv("GOMULU_WORKERLAR"))
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await cache.close_cache()
    await event_bus.close_queue()
    await db.close_pool()


# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("business")

app = FastAPI(title="Business Service", lifespan=lifespan)
izleme.kur(app, "business")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "business")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# business:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: uygulama ayakta mı? (DB'ye bakmaz — süreç yaşıyor mu yeter.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: business_db'ye bağlanabiliyor muyuz? K8s trafik göndermeden önce sorar.

    DB cevap vermiyorsa 503 döner → K8s bu pod'a istek yollamaz.
    """
    if await db.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /business-api/* uçları (işletme CRUD; sonraki dilimlerde arama/nearby/yıldız/yorum)
app.include_router(businesses_router)
# /business-api/cekilisler/* uçları (#51 — işletme çekilişi, ayrı dosya: businesses.py
# zaten 1300+ satır)
app.include_router(cekilis_router)
app.include_router(chef_ic_router)       # Chef v2 eylem kartları (salt okunur)
# Faz 10: çalışanlar, anlık doluluk, salon
app.include_router(doluluk_router)
# Faz 11: masa rezervasyonu
app.include_router(rezervasyon_router)
# /geo/* uçları (il + ilçe referansı — public)
app.include_router(geo_router)
# /business-api/admin/* — role="admin" zorunlu (#57, #58)
app.include_router(admin_router)
# Faz 9: admin paneli iç uçları (yalnız auth çağırır)
app.include_router(admin_internal_router)
