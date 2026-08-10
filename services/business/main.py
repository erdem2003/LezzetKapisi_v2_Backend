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

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from shared import cache, event_bus

from services.business import db
from services.business.config import settings
from services.business.routers.businesses import router as businesses_router
from services.business.routers.geo import router as geo_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce DB havuzunu, kuyruk ve cache bağlantısını hazırla ---
    await db.init_pool()
    await event_bus.init_queue(settings.redis_queue_url)   # stream:mail'e iş bırakmak için
    await cache.init_cache(settings.redis_cache_url)       # geo gibi statik veriyi cache'lemek için
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await cache.close_cache()
    await event_bus.close_queue()
    await db.close_pool()


app = FastAPI(title="Business Service", lifespan=lifespan)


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
# /geo/* uçları (il + ilçe referansı — public)
app.include_router(geo_router)
