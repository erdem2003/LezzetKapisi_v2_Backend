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

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from shared import event_bus

from services.user import db
from services.user.config import settings
from services.user.routers.users import router as users_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce user_db havuzunu + kuyruk bağlantısını hazırla ---
    await db.init_pool()
    await event_bus.init_queue(settings.redis_queue_url)   # hoş geldin maili yayını (best-effort)
    yield
    # --- kapanış: açık bağlantıları düzgünce bırak ---
    await event_bus.close_queue()
    await db.close_pool()


app = FastAPI(title="User Service", lifespan=lifespan)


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
