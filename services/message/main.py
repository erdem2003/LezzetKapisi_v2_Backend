"""
Message servisi — FastAPI uygulaması (Faz 8).

Sorumluluk: arkadaşlık (istek/kabul/çıkarma), özel mesajlaşma, işletme sohbeti ve
bunların gerçek zamanlı (WebSocket) katmanı. Kimlik Auth servisindedir; burada
yalnızca "kim kiminle konuşabilir" ve "ne konuşuldu" durur.

DURUM TUTAN TEK SERVİS: WebSocket bağlantısı belirli bir SÜREÇTE yaşar. Buna rağmen
yatay ölçeklenebilir, çünkü süreçler arasında PAYLAŞILAN durum yoktur — her replica
yalnız kendi bağlantılarını bilir, haber Redis Pub/Sub ile dağılır (F4).

lifespan: message_db havuzu + kuyruk (push olayları) + cache (Pub/Sub ve işletme
ayarı önbelleği) açılır, kapanışta düzgünce bırakılır.

Çalıştırma (proje kökünden):
    python -m uvicorn services.message.main:app --reload --port 8007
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

from services.message import db
from services.message.config import settings
from services.message.realtime import pubsub
from services.message.routers.admin_internal import router as admin_internal_router
from services.message.routers.conversations import router as conversations_router
from services.message.routers.friends import router as friends_router
from services.message.routers.kararlar import router as kararlar_router
from services.message.routers.ws import router as ws_router, teslim_et


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: trafik gelmeden önce bağlantılar hazır olsun ---
    await db.init_pool()
    # Kuyruk: yeni mesaj / arkadaşlık isteği push bildirimleri (best-effort, F5).
    await event_bus.init_queue(settings.redis_queue_url)
    # Cache: işletme "mesajlaşma açık mı" ayarı + (F4) WebSocket Pub/Sub kanalları.
    await cache.init_cache(settings.redis_cache_url)
    # Replica'lar arasi anlik haber kanali (WebSocket duyurulari).
    # Cache Redis'ine baglanir: duyuru kaybolabilir, gercek kayit PostgreSQL'de.
    await pubsub.baslat(settings.redis_cache_url, teslim_et)
    # Ucretsiz bulut planinda worker tipi yok (bkz. shared/embedded_workers).
    gomulu_workerlari_baslat(os.getenv("GOMULU_WORKERLAR"))
    yield
    # --- kapanış ---
    await pubsub.kapat()
    await cache.close_cache()
    await event_bus.close_queue()
    await db.close_pool()


# --- yapılandırılmış log (JSON) + istek kimliği ---
setup_logging("message")

app = FastAPI(title="Message Service", lifespan=lifespan)
izleme.kur(app, "message")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "message")

# /metrics — prometheus compose ağı içinden doğrudan sorar, gateway dışarı açmaz.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: süreç ayakta mı? (DB'ye bakmaz.)"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: message_db'ye bağlanabiliyor muyuz?

    DB cevap vermiyorsa 503 → K8s bu pod'a istek/WebSocket yollamaz.
    """
    if await db.ping():
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


# /message-api/* uçları
app.include_router(friends_router)
app.include_router(conversations_router)
app.include_router(kararlar_router)      # Faz 12 — grup kararı
app.include_router(ws_router)
# Faz 9: admin paneli iç uçları (yalnız auth çağırır)
app.include_router(admin_internal_router)
