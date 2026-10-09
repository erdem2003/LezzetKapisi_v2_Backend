"""
Menu servisi — FastAPI uygulaması (Dilim 0: iskelet).

Sonraki dilimlerde: menu_items CRUD (+ food_categories + Redis cache), işletmeye göre
menü listeleme, menu_stars / price_performance / menu_comments (event/worker ile).

lifespan: uygulama AÇILIRKEN menu_db havuzunu açar (init_pool), KAPANIRKEN kapatır
(close_pool). Havuz ilk istekten önce hazır olur (bkz. db.py yarış koşulu notu).

Çalıştırma (proje kökünden):
    python -m uvicorn services.menu.main:app --reload --port 8005
"""

from shared import izleme
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator

from shared.logging_setup import install_request_id, setup_logging
from shared import cache, event_bus

from services.menu import db
from services.menu.config import settings
from services.menu.routers.admin_internal import router as admin_internal_router
from services.menu.routers.menu import router as menu_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce menu_db havuzunu + cache + kuyruk bağlantısını hazırla ---
    await db.init_pool()
    await cache.init_cache(settings.redis_cache_url)   # menü + food_categories cache'i (geo deseni)
    await event_bus.init_queue(settings.redis_queue_url)   # yıldız/fiyat-perf event'i (stream:star) yayını
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await event_bus.close_queue()
    await cache.close_cache()
    await db.close_pool()


# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("menu")

app = FastAPI(title="Menu Service", lifespan=lifespan)
izleme.kur(app, "menu")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "menu")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# menu:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: uygulama ayakta mı? (DB'ye bakmaz — süreç yaşıyor mu yeter.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: menu_db'ye bağlanabiliyor muyuz? K8s trafik göndermeden önce sorar.

    DB cevap vermiyorsa 503 döner → K8s bu pod'a istek yollamaz.
    """
    if await db.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /menu-api/* uçları (menü CRUD + food-categories; cache'li)
app.include_router(menu_router)
# Faz 9: admin paneli iç uçları (yalnız auth çağırır)
app.include_router(admin_internal_router)
