"""
User servisi — FastAPI uygulaması (Dilim 0: iskelet).

Sonraki dilimlerde: users profil CRUD + JWT (get_current_user) + GATE
(GET /users/me → 404 profil yok / 200 var — Business'taki GATE'in aynısı).
Kimlik doğrulama Auth servisindedir; User yalnızca PROFİL tutar (şifre görmez).

lifespan: uygulama AÇILIRKEN user_db havuzunu açar (init_pool), KAPANIRKEN kapatır
(close_pool). Havuz ilk istekten önce hazır olur (bkz. db.py yarış koşulu notu).

Çalıştırma (proje kökünden):
    python -m uvicorn services.user.main:app --reload --port 8006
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

from services.user import db
from services.user.config import settings
from services.user.routers.admin_internal import router as admin_internal_router
from services.user.routers.odul import router as odul_router
from services.user.routers.users import router as users_router
from services.user.routers.chef_hafiza import ic as chef_hafiza_ic_router, router as chef_hafiza_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce user_db havuzunu + kuyruk bağlantısını hazırla ---
    await db.init_pool()
    await event_bus.init_queue(settings.redis_queue_url)   # hoş geldin maili yayını (best-effort)
    # #4 — hesap bazlı hız sınırı sayaçları Cache Redis'te tutulur (shared/ratelimit.py).
    # Bağlantı kurulmazsa sınır FAIL-OPEN çalışır (istek geçer) — kalkan, kimlik değil.
    # Ödüllü reklam hakları da AYNI Cache Redis'te (shared/odul.py); orada Redis yoksa 503.
    await cache.init_cache(settings.redis_cache_url)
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
setup_logging("user")

app = FastAPI(title="User Service", lifespan=lifespan)
izleme.kur(app, "user")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "user")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# user:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: uygulama ayakta mı? (DB'ye bakmaz — süreç yaşıyor mu yeter.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: user_db'ye bağlanabiliyor muyuz? K8s trafik göndermeden önce sorar.

    DB cevap vermiyorsa 503 döner → K8s bu pod'a istek yollamaz.
    """
    if await db.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /user-api/* uçları (profil CRUD + GATE)
app.include_router(users_router)
app.include_router(chef_hafiza_router)      # Chef v2 Defter + sohbet geçmişi
app.include_router(chef_hafiza_ic_router)
# Faz 9: admin paneli iç uçları (yalnız auth çağırır)
app.include_router(admin_internal_router)
# Ödüllü reklam: /user-api/odul/* (hak defteri Cache Redis'te — shared/odul.py)
app.include_router(odul_router)
