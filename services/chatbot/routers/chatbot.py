"""
/chatbot/* uçları.

  POST /chatbot/send_prompt  → soru (+ opsiyonel konum) → yapısal cevap
  POST /chatbot/send_prompt/stream → aynısı, SSE ile token token akış
  POST /chatbot/transcribe   → ses dosyası → metin (Whisper, STT)
  POST /chatbot/speak        → metin → ses (TTS, #62 — transcribe'ın tersi)

Üçü de JWT ister (shared/auth_dep). Kimlik token'dan okunur; istemcinin
gönderdiği bir kimliğe GÜVENİLMEZ (bkz. schemas.py notu).
"""

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from shared.auth_dep import CurrentUser, get_current_user
from shared.internal_auth import require_internal_token
from shared.ratelimit import rate_limit

from services.chatbot import graph as agent
from services.chatbot import summary as ozetleyici
from services.chatbot.config import settings
from services.chatbot.schemas import (
    PromptRequest, PromptResponse, SpeakRequest, TranscribeResponse,
)
from services.chatbot import kimlik
from services.chatbot import oturum

# --- #4 — chatbot uçlarında hız sınırı KRİTİK: her istek OpenAI'ye para harcıyor ---
# NGINX'in IP limiti (5r/s burst) kimliksiz seli eler; bu katman TEK BİR HESABIN
# faturayı şişirmesini engeller.
SOHBET_LIMITI = rate_limit("chatbot", limit=30, window_s=3600)      # 30 soru / saat
SES_LIMITI = rate_limit("transcribe", limit=20, window_s=3600)      # 20 ses kaydı / saat
TTS_LIMITI = rate_limit("tts", limit=30, window_s=3600)             # 30 sesli yanıt / saat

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
    user: CurrentUser = Depends(SOHBET_LIMITI),   # #4: hesap bazlı sınır (her istek = maliyet)
) -> PromptResponse:
    """Kullanıcının sorusunu LangGraph akışına verir ve yapısal cevabı döner."""
    konum = None
    if body.latitude is not None and body.longitude is not None:
        konum = {"latitude": body.latitude, "longitude": body.longitude}

    # #14 — Soruyu soranın kimliği. JWT'den geliyor ve YALNIZCA sunucu belirliyor;
    # tool parametresi OLARAK GEÇİRİLMİYOR (gerekçe: services/chatbot/kimlik.py).
    # Model ne yazarsa yazsın bu değeri değiştiremez.
    kimlik.ayarla(user.user_id)
    sohbet_id, gecmis = await _oturum_ac(user.user_id, body.sohbet_id)

    try:
        cevap = await agent.sor(body.prompt, konum, gecmis=gecmis)
    except RuntimeError as e:
        # OPENAI_API_KEY yok gibi yapılandırma hataları — 503, çünkü kullanıcının
        # isteğinde bir sorun yok, servis eksik yapılandırılmış.
        log.error("Chatbot yapilandirma hatasi: %s", e)
        raise HTTPException(status_code=503, detail="Asistan şu an kullanılamıyor.") from e
    except Exception as e:
        log.exception("Chatbot akisi basarisiz: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Asistan yanıt üretemedi.") from e

    await oturum.kaydet(user.user_id, sohbet_id, body.prompt, cevap)
    return PromptResponse(
        type=cevap.get("type", "text"),
        text=cevap.get("text"),
        data=cevap.get("data") or [],
        used_tools=cevap.get("used_tools") or [],
        sohbet_id=sohbet_id,
    )


async def _oturum_ac(kullanici: str, istenen: "str | None") -> "tuple[str, list]":
    """Chef v2 oturum hafızası: geçerli bir sohbet_id geldiyse önceki turları yükler,
    gelmediyse yeni sohbet kimliği üretir. Anahtar kullanıcıya özel (oturum.py)."""
    if oturum.gecerli_mi(istenen):
        return istenen, oturum.mesajlara_cevir(await oturum.yukle(kullanici, istenen))
    return oturum.yeni_sohbet_id(), []


# SSE nabzı: tool turunda ve LLM düşünürken dakikaya yakın hiç bayt akmayabiliyor.
# İstemcinin okuma zaman aşımı (mobil OkHttp 70 sn) ve aradaki vekiller boştaki bağlantıyı
# kesmesin diye bu aralıkla SSE YORUM satırı (": nabiz") yollanır — istemci yok sayar.
NABIZ_S = 15.0


def _sse(olay: str, veri: dict) -> str:
    """Tek SSE çerçevesi. JSON tek satır olduğu için çok satırlı `data:` gerekmez."""
    return f"event: {olay}\ndata: {json.dumps(veri, ensure_ascii=False)}\n\n"


@router.post("/send_prompt/stream")
async def send_prompt_stream(
    body: PromptRequest,
    user: CurrentUser = Depends(SOHBET_LIMITI),   # aynı hesap kotası: akış da bir soru
) -> StreamingResponse:
    """`send_prompt`'un Server-Sent Events hâli: cevap token token akar.

    Olay sırası: durum* → token* (araya sifirla girebilir) → sonuc → bitti.
    Hata olursa `hata` olayı gelir ve akış kapanır — HTTP durumu 200 kalır, çünkü
    başlıklar ilk bayttan önce gönderildi; istemci hatayı olaydan okur.

    Neden SSE, WebSocket değil: akış tek yönlü (sunucu → istemci), istek zaten
    tek bir POST. SSE düz HTTP; gateway'de proxy_buffering kapatmak dışında
    ek altyapı istemiyor, JWT/limit katmanı olduğu gibi çalışıyor.
    """
    konum = None
    if body.latitude is not None and body.longitude is not None:
        konum = {"latitude": body.latitude, "longitude": body.longitude}

    kuyruk: asyncio.Queue = asyncio.Queue()
    BITTI = object()

    async def uret():
        # Graph TEK bir görevde koşar, olayları kuyruğa bırakır. Kimlik bu görevin
        # İÇİNDE konuluyor: tool'lar contextvar'ı buradan görür (#14 — kimlik yalnızca JWT'den).
        kimlik.ayarla(user.user_id)
        try:
            sohbet_id, gecmis = await _oturum_ac(user.user_id, body.sohbet_id)
            async for olay, veri in agent.sor_akis(body.prompt, konum, gecmis=gecmis):
                if olay == "sonuc":
                    await oturum.kaydet(user.user_id, sohbet_id, body.prompt, veri)
                    veri = PromptResponse(
                        type=veri.get("type", "text"),
                        text=veri.get("text"),
                        data=veri.get("data") or [],
                        used_tools=veri.get("used_tools") or [],
                        sohbet_id=sohbet_id,
                    ).model_dump()
                await kuyruk.put(_sse(olay, veri))
        except RuntimeError as e:
            log.error("Chatbot yapilandirma hatasi: %s", e)
            await kuyruk.put(_sse("hata", {"detail": "Asistan şu an kullanılamıyor."}))
        except Exception:
            log.exception("Chatbot akisi basarisiz (stream): sub=%s", user.user_id)
            await kuyruk.put(_sse("hata", {"detail": "Asistan yanıt üretemedi."}))
        finally:
            await kuyruk.put(BITTI)

    async def akis():
        gorev = asyncio.create_task(uret())
        try:
            while True:
                try:
                    parca = await asyncio.wait_for(kuyruk.get(), timeout=NABIZ_S)
                except asyncio.TimeoutError:
                    yield ": nabiz\n\n"
                    continue
                if parca is BITTI:
                    break
                yield parca
            yield _sse("bitti", {})
        finally:
            # İstemci koptuysa (uygulama kapandı, sohbet silindi) graph'ı da durdur:
            # yarım kalan OpenAI çağrıları boşuna ücretlenmesin.
            gorev.cancel()

    return StreamingResponse(
        akis(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",     # nginx: bu yanıtı tamponlama, parça parça ilet
        },
    )


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(SES_LIMITI),   # #4: hesap bazlı sınır (her istek = maliyet)
) -> TranscribeResponse:
    """Ses kaydını metne çevirir.

    #26 (SESLİ YORUM) — bu uç artık yalnız sohbet için değil: mobil, kullanıcı yorumu
    KONUŞARAK bıraktığında da burayı çağırır, dönen metni normal yorum ucuna gönderir
    (→ stream:comment → BERT → labels). Yani üç mevcut parça (Whisper + kuyruk + BERT)
    tek satır yeni altyapı olmadan birleşir. SES DOSYASI HİÇBİR YERDE SAKLANMAZ:
    bellekte işlenir, yanıtta yalnızca metin döner — hem KVKK hem depolama açısından temiz.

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

        istemci = AsyncOpenAI(api_key=settings.openai_api_key, max_retries=4, timeout=45)
        sonuc = await istemci.audio.transcriptions.create(
            model=settings.transcribe_model,
            file=(file.filename or "ses.m4a", icerik),
            # Dil sabit: uygulama Türkçe. Belirtilmezse Whisper sessiz/gürültülü kayıtta
            # rastgele dil "duyuyor" (testte sessizlik → Gürcüce metin döndü).
            language="tr",
        )
    except Exception as e:
        log.exception("Ses metne cevrilemedi: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Ses metne çevrilemedi.") from e

    return TranscribeResponse(text=sonuc.text)


@router.post("/speak")
async def speak(
    body: SpeakRequest,
    user: CurrentUser = Depends(TTS_LIMITI),   # #4: hesap bazlı sınır (her istek = maliyet)
) -> StreamingResponse:
    """#62 — metni sese çevirir (TTS). `/transcribe`nin (STT) tersi.

    SES DOSYASI HİÇBİR YERDE SAKLANMAZ — `/transcribe`deki aynı KVKK/depolama gerekçesi:
    OpenAI'den gelen ses baytları doğrudan istemciye akıtılır, diskte/GCS'te iz kalmaz.
    Gövde keyfi uzun bir metin DEĞİL (`SpeakRequest` aynı 2000 karakter sınırını taşır) —
    yoksa bu uç, chatbot'un maliyet sınırını (#4) dolandıran bir "bedava TTS servisi"ne
    dönüşürdü.
    """
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Asistan şu an kullanılamıyor.")

    try:
        from openai import AsyncOpenAI

        istemci = AsyncOpenAI(api_key=settings.openai_api_key, max_retries=4, timeout=45)
        yanit = await istemci.audio.speech.create(
            model=settings.tts_model,
            voice=settings.tts_voice,
            input=body.text,
            response_format="mp3",
        )
    except Exception as e:
        log.exception("Metin sese cevrilemedi: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Sesli yanıt üretilemedi.") from e

    return StreamingResponse(iter([yanit.content]), media_type="audio/mpeg")


# ---------------------------------------------------------------------------
# internal — #15: yorum özetini üret (NLP Worker, yorumu sınıflandırdıktan SONRA çağırır)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/summary/business/{business_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_refresh_summary(business_id: str, force: bool = False):
    """İÇ UÇ — işletmenin yorum özetini üretip cache'e yazar (summary:business:{id}).

    İSTEK YOLUNDA DEĞİL: bu ucu kullanıcı değil NLP Worker çağırır. Business servisi
    özeti yalnızca cache'ten okur, hiçbir LLM çağrısı beklemez.

    Eşik tutmuyorsa (az yorum / yeterince yeni yorum yok) sessizce hiçbir şey yapmaz —
    204 yine döner, çünkü "üretilmedi" bir hata değil normal bir sonuçtur.
    LLM/ağ hatasında 502 → worker ACK'lemez, sonra tekrar dener."""
    try:
        await ozetleyici.ozet_uret(business_id, zorla=force)
    except Exception as e:
        log.error("Ozet uretimi basarisiz (business=%s): %s", business_id, e)
        raise HTTPException(status_code=502, detail="Özet üretilemedi.") from e
