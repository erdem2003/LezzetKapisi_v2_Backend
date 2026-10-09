"""
Chatbot servisi — LangGraph agent + RAG.

DİĞER SERVİSLERDEN İKİ FARKI VAR:

1. KENDİ VERİTABANI YOK. menu_db/business_db'ye hiç bağlanmaz; veriyi business/menu
   servislerinin internal HTTP uçlarından okur (bkz. db.py, F4 mimari denetimi —
   eski `chatbot_ro` salt-okunur Postgres rolü kaldırıldı).

2. DIŞ SERVİSE BAĞIMLI (OpenAI). Bu yüzden /ready yalnızca business/menu servislerine
   bakar: OpenAI'ye her yoklamada istek atmak hem para harcar hem gereksiz gecikme yaratır.
   Anahtar eksikse uçlar 503 döner, servis yine de ayakta kalır.

Çalıştırma (proje kökünden):
    python -m uvicorn services.chatbot.main:app --reload --port 8008
"""

from shared import izleme
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from shared.logging_setup import install_request_id, setup_logging
from fastapi.responses import JSONResponse

from shared import cache

from services.chatbot import db
from services.chatbot.config import settings
from services.chatbot.routers.chatbot import router as chatbot_router


def _rag_isit() -> None:
    """Vektör deposunu aç ve bir sorguyla embedding/indeks yolunu ısıt. Hata yutulur:
    anahtar ya da Chroma yoksa servis yine çalışır, RAG zaten atlanır."""
    try:
        from services.chatbot.graph import vectorstore
        depo = vectorstore()
        if depo is not None:
            depo.similarity_search("isinma", k=1)
    except Exception as e:  # noqa: BLE001
        logging.getLogger("chatbot").warning("RAG isinmasi basarisiz: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: business/menu'ye giden paylaşılan HTTP istemcilerini hazırla ---
    await db.init_pools()
    # #15 — üretilen yorum özeti Cache Redis'e yazılır; Business servisi AYNI anahtarı okur
    # (summary:business:{id}). İki servis arasındaki tek bağ bu anahtar — senkron çağrı yok.
    await cache.init_cache(settings.redis_cache_url)
    # Chef v2 hız: vektör deposu (Chroma) ilk soruda açılınca o soru ~20 sn bekliyordu
    # (ölçüm 2026-10-09). Açılışta ARKA PLANDA ısıt; servis bunu beklemeden kalkar.
    asyncio.get_running_loop().run_in_executor(None, _rag_isit)
    yield
    # --- kapanış ---
    await cache.close_cache()
    await db.close_pools()


# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("chatbot")

app = FastAPI(title="Chatbot Service", lifespan=lifespan)
izleme.kur(app, "chatbot")   # #55 OpenTelemetry — OTEL_EXPORTER_OTLP_ENDPOINT yoksa no-op
install_request_id(app, "chatbot")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# chatbot:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)


@app.get("/health")
async def health():
    """Liveness probe: süreç ayakta mı?"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: business/menu servislerine ulaşabiliyor muyuz?

    `openai_key` bilgisi teşhis içindir; eksikse servis 'not ready' SAYILMAZ —
    veri uçları çalışmaya devam eder, yalnızca sohbet 503 döner.
    """
    if await db.ping():
        return {"status": "ready", "openai_key": bool(settings.openai_api_key)}
    return JSONResponse(status_code=503, content={"status": "not ready"})


app.include_router(chatbot_router)
