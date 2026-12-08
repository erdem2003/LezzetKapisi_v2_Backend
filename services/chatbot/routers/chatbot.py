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

from shared.dil import cevir, istek_dili

from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_auth import require_internal_token
from shared.ratelimit import kota_durumu, rate_limit

from services.chatbot import graph as agent
from services.chatbot import summary as ozetleyici
from services.chatbot.config import settings
from services.chatbot.schemas import (
    KotaOut, PromptRequest, PromptResponse, SpeakRequest, TranscribeResponse,
)
from services.chatbot import kimlik
from services.chatbot import hafiza, oturum
from services.chatbot import saglayici

# --- #4 — chatbot uçlarında hız sınırı KRİTİK: her istek OpenAI'ye para harcıyor ---
# NGINX'in IP limiti (5r/s burst) kimliksiz seli eler; bu katman TEK BİR HESABIN
# faturayı şişirmesini engeller.
# 2026-12-01 (kullanıcı kararı): 30 → 10. 2026-12-05 (kullanıcı kararı): 10 → 4.
# Hak bitince ödüllü reklamla +10 soru.
SOHBET_KOTA, SOHBET_PENCERE = 4, 3600
SOHBET_LIMITI = rate_limit("chatbot", limit=SOHBET_KOTA, window_s=SOHBET_PENCERE)   # 4 soru / saat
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
    kimlik.rol_ayarla(user.role)
    (sohbet_id, gecmis), hb = await asyncio.gather(
        _oturum_ac(user.user_id, body.sohbet_id), hafiza.baglam(user.user_id))
    kimlik.butce_ayarla(hb.get("butce"))

    try:
        cevap = await agent.sor(body.prompt, konum, gecmis=await _kapsamli(body.isletme_id, _defterli(hb, gecmis)))
    except Exception as e:
        kod, durum, mesaj = _hata_siniflandir(e)
        if kod == "yapilandirma":
            log.error("Chatbot yapilandirma hatasi: %s", e)
        else:
            log.exception("Chatbot akisi basarisiz (%s): sub=%s", kod, user.user_id)
        basliklar = {"X-Hata-Kodu": kod}
        if kod == "servis_yogun":
            basliklar["Retry-After"] = str(YOGUN_BEKLE_S)
        raise HTTPException(status_code=durum, detail=mesaj, headers=basliklar) from e

    await oturum.kaydet(user.user_id, sohbet_id, body.prompt, cevap)
    _kalici_yaz(hb, user.user_id, sohbet_id, body.prompt, cevap)
    return await _yanit(cevap, sohbet_id, user.user_id, hb)


def _defterli(hb: dict, gecmis: list) -> list:
    """Defter özetini (Tadım'ın bildikleri + hassasiyetler) geçmişin başına ekler."""
    from langchain_core.messages import SystemMessage
    metin = hafiza.baglam_metni(hb.get("bilgiler") or [], hb.get("butce"))
    return ([SystemMessage(content=metin)] if metin else []) + list(gecmis or [])


async def _kapsamli(isletme_id, gecmis: list) -> list:
    """Figma 48 "Tadım'a sor": işletme sayfasından açılan sohbeti o işletmeyle sınırlar."""
    if not isletme_id:
        return gecmis
    from langchain_core.messages import SystemMessage
    from services.chatbot import db
    from services.chatbot.repository import business_repo
    try:
        ad = ((await business_repo.by_ids(db.business_http(), [isletme_id])) or [{}])[0].get("business_name")
    except Exception:  # noqa: BLE001 — ad bulunamazsa kimlikle sınırlamak yine yeterli
        ad = None
    not_ = (f"KAPSAM: Kullanıcı {ad or 'bir işletmenin'} sayfasından soruyor (business_id={isletme_id}). "
            "Cevaplarını bu işletmeyle sınırla; araçlara business_ids=[bu kimlik] ver. Kimliği yazma.")
    return [SystemMessage(content=not_)] + list(gecmis)


def _kalici_yaz(hb: dict, kullanici: str, sohbet_id: str, soru: str, cevap: dict) -> None:
    """Rıza varsa turu kalıcı geçmişe yaz ve tercih çıkar — ikisi de yanıttan SONRA, arka planda."""
    if hb.get("acik"):
        asyncio.create_task(hafiza.tur_kaydet(kullanici, sohbet_id, soru, cevap))
        asyncio.create_task(hafiza.bilgi_cikar(kullanici, soru))


# OpenAI tarafı yoğun/erişilemez: kütüphane 4 kez denedi, yine olmadı. İstemci bu kadar
# bekleyip kendisi bir kez daha dener ("Servis yoğun" ekranı, otomatik yeniden deneme).
YOGUN_BEKLE_S = 20


def _hata_siniflandir(e: Exception) -> "tuple[str, int, str]":
    """Hata → (kod, HTTP durumu, kullanıcı mesajı). Kod mobilde hangi durum ekranının
    çizileceğini seçer (hafiza/chef-v2.md §19); mesajlar eski istemci için aynı kaldı."""
    if isinstance(e, RuntimeError):
        # OPENAI_API_KEY yok gibi yapılandırma hataları — kullanıcının isteğinde sorun yok.
        return "yapilandirma", 503, cevir("Asistan şu an kullanılamıyor.")
    try:
        import openai
        yogun = (openai.RateLimitError, openai.APITimeoutError,
                 openai.APIConnectionError, openai.InternalServerError)
    except ImportError:          # pragma: no cover — openai langchain_openai ile gelir
        yogun = ()
    if yogun and isinstance(e, yogun):
        return "servis_yogun", 503, cevir("Asistan şu an çok yoğun, birazdan tekrar dene.")
    return "genel", 502, cevir("Asistan yanıt üretemedi.")


async def _yanit(cevap: dict, sohbet_id: str, kullanici: str, hb: "dict | None" = None) -> PromptResponse:
    return PromptResponse(
        type=cevap.get("type", "text"),
        text=cevap.get("text"),
        data=cevap.get("data") or [],
        used_tools=cevap.get("used_tools") or [],
        sohbet_id=sohbet_id,
        durum=cevap.get("durum"),
        kuponlar=cevap.get("kuponlar"),
        kota=await kota_durumu("chatbot", kullanici, SOHBET_KOTA, SOHBET_PENCERE),
        hafiza=({"acik": bool(hb.get("acik")), "soruldu": bool(hb.get("soruldu", True))} if hb else None),
    )


async def _oturum_ac(kullanici: str, istenen: "str | None") -> "tuple[str, list]":
    """Chef v2 oturum hafızası: geçerli bir sohbet_id geldiyse önceki turları yükler,
    gelmediyse yeni sohbet kimliği üretir. Anahtar kullanıcıya özel (oturum.py)."""
    if oturum.gecerli_mi(istenen):
        kayit = await oturum.yukle(kullanici, istenen)
        if not kayit.get("mesajlar"):
            # Redis oturumu (24 sa) düşmüş eski sohbete dönüş (Figma 38): rıza varken kalıcı
            # geçmişe yazılmışsa son mesajlarla devam et.
            eski = await hafiza.eski_sohbet(kullanici, istenen)
            kayit = {"ozet": None, "mesajlar": [{"rol": m["rol"], "metin": m["metin"], "kartlar": m.get("kartlar")}
                                                for m in eski]}
        return istenen, oturum.mesajlara_cevir(kayit)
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
        kimlik.rol_ayarla(user.role)
        try:
            (sohbet_id, gecmis), hb = await asyncio.gather(
                _oturum_ac(user.user_id, body.sohbet_id), hafiza.baglam(user.user_id))
            kimlik.butce_ayarla(hb.get("butce"))
            gecmis = await _kapsamli(body.isletme_id, _defterli(hb, gecmis))
            async for olay, veri in agent.sor_akis(body.prompt, konum, gecmis=gecmis):
                if olay == "sonuc":
                    await oturum.kaydet(user.user_id, sohbet_id, body.prompt, veri)
                    _kalici_yaz(hb, user.user_id, sohbet_id, body.prompt, veri)
                    veri = (await _yanit(veri, sohbet_id, user.user_id, hb)).model_dump()
                await kuyruk.put(_sse(olay, veri))
        except Exception as e:
            kod, _, mesaj = _hata_siniflandir(e)
            if kod == "yapilandirma":
                log.error("Chatbot yapilandirma hatasi: %s", e)
            else:
                log.exception("Chatbot akisi basarisiz (stream, %s): sub=%s", kod, user.user_id)
            hata = {"detail": mesaj, "kod": kod}
            if kod == "servis_yogun":
                hata["tekrar_s"] = YOGUN_BEKLE_S
            await kuyruk.put(_sse("hata", hata))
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

    # Chef v2 sesli okuma: ses PARÇA PARÇA akar (önceden tamamı üretilip tek seferde
    # gönderiliyordu) → ilk ses daha erken çalar. Bağlantı açılırken hata olursa hâlâ 502;
    # açıldıktan sonra kopan akışı istemci yarım ses olarak görür.
    try:
        from openai import AsyncOpenAI

        istemci = AsyncOpenAI(api_key=settings.openai_api_key, max_retries=4, timeout=45)
        baglam = istemci.audio.speech.with_streaming_response.create(
            model=settings.tts_model,
            voice=settings.tts_voice,
            input=body.text,
            response_format="mp3",
            speed=body.hiz,
        )
        yanit = await baglam.__aenter__()
    except Exception as e:
        log.exception("Metin sese cevrilemedi: sub=%s", user.user_id)
        raise HTTPException(status_code=502, detail="Sesli yanıt üretilemedi.") from e

    async def akit():
        try:
            async for parca in yanit.iter_bytes(8192):
                yield parca
        finally:
            await baglam.__aexit__(None, None, None)

    return StreamingResponse(akit(), media_type="audio/mpeg")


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


# ---------------------------------------------------------------------------
# Figma 07 bağlamsal açılış + 47 bildirimden açılış — LLM YOK, kural tabanlı (anında, ücretsiz)
# ---------------------------------------------------------------------------
_OGUN = ((5, 11, "kahvaltı", "Günaydın! Kahvaltıya ne dersin?"),
         (11, 16, "öğle", "Öğle arası geldi. Hızlı ve doyurucu bir şey mi?"),
         (16, 23, "akşam", "Bu akşam canın ne çekiyor?"),
         (23, 29, "gece", "Gece acıktın mı? Açık yerlere bakayım."))
_BILDIRIM = {
    "kampanya": ("Yeni bir fırsat var, birlikte bakalım mı?", "Bu kampanyayı göster"),
    "cekilis": ("Çekilişin sonuçlandı. Sonucuna bakalım mı?", "Çekiliş sonucum"),
    "rezervasyon": ("Rezervasyonunla ilgili bir güncelleme var.", "Rezervasyonlarım"),
}


@router.get("/kota", response_model=KotaOut)
async def kota(user: CurrentUser = Depends(get_current_user)) -> KotaOut:
    """Chef başlığındaki soru sayacı: ekran açılınca, uygulamaya dönünce ve ödülden sonra
    çağrılır. Sayacı ARTIRMAZ. Redis yoksa tam hak döner (fail-open, rate_limit ile aynı)."""
    d = await kota_durumu("chatbot", user.user_id, SOHBET_KOTA, SOHBET_PENCERE)
    return KotaOut(**(d or {"limit": SOHBET_KOTA, "kalan": SOHBET_KOTA, "bonus": 0,
                            "toplam": SOHBET_KOTA, "yenilenme_s": SOHBET_PENCERE}))


@router.get("/acilis")
async def acilis(
    lat: "float | None" = None, lng: "float | None" = None, kaynak: "str | None" = None,
    user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Tadım'ın İLK mesajı: saat + (varsa) yakındaki açık yer ve fırsat sayısı ya da bildirim bağlamı.
    Hava durumu YOK (veri kaynağı yok; uydurmak yerine söylenmiyor)."""
    from datetime import datetime, timedelta, timezone
    from services.chatbot import db
    from services.chatbot.repository import business_repo

    if kaynak in _BILDIRIM:
        selam, cip = _BILDIRIM[kaynak]
        return {"selam": cevir(selam), "alt": None, "ogun": None, "cipler": [cip, "Bana bir şey öner"]}
    saat = datetime.now(timezone(timedelta(hours=3))).hour
    _, _, ogun, selam = next(o for o in _OGUN if o[0] <= (saat if saat >= 5 else saat + 24) < o[1])
    alt, cipler = None, ["Bana bir şey öner", "En ucuz yemekler"]
    if lat is not None and lng is not None:
        try:
            yakin, firsat = await asyncio.gather(
                business_repo.nearby(db.business_http(), lat, lng, 2000, 20),
                business_repo.yakin_firsatlar(db.business_http(), lat, lng),
            )
            acik = sum(1 for b in yakin if b.get("open_now"))
            firsat_sayisi = len(firsat.get("kampanyalar") or []) + len(firsat.get("cekilisler") or [])
            en = istek_dili() == "en"
            parcalar = [(f"{acik} open places within 2 km" if en else f"2 km içinde {acik} açık yer")] if acik else []
            if firsat_sayisi:
                parcalar.append(f"{firsat_sayisi} deals" if en else f"{firsat_sayisi} fırsat")
            alt = " · ".join(parcalar) or None
            cipler = (["Yakınımda ne var?"] + (["Fırsatlar"] if firsat_sayisi else [])
                      + (["Akşam planı yap"] if ogun == "akşam" else []) + ["Bana bir şey öner"])
        except Exception as e:  # noqa: BLE001 — açılış mesajı best-effort
            log.warning("acilis baglami alinamadi: %s", e)
    return {"selam": cevir(selam), "alt": alt, "ogun": ogun, "cipler": cipler[:4]}


# ---------------------------------------------------------------------------
# Admin — sohbet modeli kullanımı (2026-12-01). Hangi soruyu hangi sağlayıcı cevapladı,
# kaç çağrı/hata/kota hatası oldu; günlük kırılım. Veri Cache Redis sayaçlarından.
# ---------------------------------------------------------------------------
@router.get("/admin/llm-istatistik")
async def admin_llm_istatistik(
    gun: int = 7,
    admin: CurrentUser = Depends(require_role("admin")),
):
    if gun < 1 or gun > 90:
        raise HTTPException(status_code=422, detail="gun 1 ile 90 arasında olmalı.")
    return await saglayici.istatistik(gun)
