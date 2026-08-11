"""
/chatbot/* uçları.

  POST /chatbot/send_prompt  → soru (+ opsiyonel konum) → yapısal cevap
  POST /chatbot/transcribe   → ses dosyası → metin (Whisper)

İkisi de JWT ister (shared/auth_dep). Kimlik token'dan okunur; istemcinin
gönderdiği bir kimliğe GÜVENİLMEZ (bkz. schemas.py notu).
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from shared.auth_dep import CurrentUser, get_current_user

from services.chatbot import graph as agent
from services.chatbot.config import settings
from services.chatbot.schemas import PromptRequest, PromptResponse, TranscribeResponse

router = APIRouter(prefix="/chatbot", tags=["chatbot"])
log = logging.getLogger("chatbot")

# Ses dosyası üst sınırı — büyük dosya hem maliyet hem bellek riski.
MAX_SES_MB = 10
IZINLI_SES_TIPLERI = {
    "audio/mpeg", "audio/mp3", "audio/mp4", "audio/m4a", "audio/x-m4a",
    "audio/wav", "audio/x-wav", "audio/webm", "audio/ogg",
}


@router.post("/send_prompt", response_model=PromptResponse)
async def send_prompt(
    body: PromptRequest,
    user: CurrentUser = Depends(get_current_user),
) -> PromptResponse:
    """Kullanıcının sorusunu LangGraph akışına verir ve yapısal cevabı döner."""
    konum = None
    if body.latitude is not None and body.longitude is not None:
        konum = {"latitude": body.latitude, "longitude": body.longitude}

    try:
        cevap = await agent.sor(body.prompt, konum)
    except RuntimeError as e:
        # OPENAI_API_KEY yok gibi yapılandırma hataları — 503, çünkü kullanıcının
        # isteğinde bir sorun yok, servis eksik yapılandırılmış.
        log.error("Chatbot yapilandirma hatasi: %s", e)
        raise HTTPException(status_code=503, detail="Asistan şu an kullanılamıyor.") from e
    except Exception as e:
        log.exception("Chatbot akisi basarisiz: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Asistan yanıt üretemedi.") from e

    return PromptResponse(
        type=cevap.get("type", "text"),
        text=cevap.get("text"),
        data=cevap.get("data") or [],
        used_tools=cevap.get("used_tools") or [],
    )


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
) -> TranscribeResponse:
    """Ses kaydını metne çevirir (kullanıcı mikrofonla soru sorabilsin diye).

    v1'de dosya GEÇİCİ olarak diske yazılıyordu; burada bellekten gönderiliyor —
    diskte iz kalmaz, eşzamanlı isteklerde dosya adı çakışması olmaz ve
    konteynerde yazılabilir dizin gerekmez (imaj root olmayan kullanıcıyla çalışıyor).
    """
    if file.content_type and file.content_type not in IZINLI_SES_TIPLERI:
        raise HTTPException(status_code=415, detail="Desteklenmeyen ses biçimi.")

    icerik = await file.read()
    if not icerik:
        raise HTTPException(status_code=400, detail="Ses dosyası boş.")
    if len(icerik) > MAX_SES_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Ses dosyası {MAX_SES_MB} MB'ı aşamaz.")

    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Asistan şu an kullanılamıyor.")

    try:
        from openai import AsyncOpenAI

        istemci = AsyncOpenAI(api_key=settings.openai_api_key)
        sonuc = await istemci.audio.transcriptions.create(
            model=settings.transcribe_model,
            file=(file.filename or "ses.m4a", icerik),
        )
    except Exception as e:
        log.exception("Ses metne cevrilemedi: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Ses metne çevrilemedi.") from e

    return TranscribeResponse(text=sonuc.text)
