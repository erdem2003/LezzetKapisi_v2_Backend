"""
Chatbot servisi — LangGraph agent + RAG.

DİĞER SERVİSLERDEN İKİ FARKI VAR:

1. KENDİ VERİTABANI YOK. menu_db ve business_db'yi `chatbot_ro` kullanıcısıyla
   SALT OKUNUR okur (bkz. config.py). Yazma yetkisi Postgres seviyesinde yoktur.

2. DIŞ SERVİSE BAĞIMLI (OpenAI). Bu yüzden /ready yalnızca veritabanlarına bakar:
   OpenAI'ye her yoklamada istek atmak hem para harcar hem gereksiz gecikme yaratır.
   Anahtar eksikse uçlar 503 döner, servis yine de ayakta kalır.

Çalıştırma (proje kökünden):
    python -m uvicorn services.chatbot.main:app --reload --port 8008
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from services.chatbot import db
from services.chatbot.config import settings
from services.chatbot.routers.chatbot import router as chatbot_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- açılış: iki salt okunur havuzu da trafik gelmeden hazırla ---
    await db.init_pools()
    yield
    # --- kapanış ---
    await db.close_pools()


app = FastAPI(title="Chatbot Service", lifespan=lifespan)


@app.get("/health")
async def health():
    """Liveness probe: süreç ayakta mı?"""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness probe: iki veritabanına da bağlanabiliyor muyuz?

    `openai_key` bilgisi teşhis içindir; eksikse servis 'not ready' SAYILMAZ —
    veri uçları çalışmaya devam eder, yalnızca sohbet 503 döner.
    """
    if await db.ping():
        return {"status": "ready", "openai_key": bool(settings.openai_api_key)}
    return JSONResponse(status_code=503, content={"status": "not ready"})


app.include_router(chatbot_router)
