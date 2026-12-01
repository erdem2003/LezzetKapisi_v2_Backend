"""
Chef sohbet modeli sırası (2026-12-01): Gemini (ücretsiz) → Groq (ücretsiz) → OpenAI GPT (ücretli).

NASIL ÇALIŞIR
  - Groq ve OpenAI aynı `ChatOpenAI` sınıfıyla (Groq için `base_url`) kurulur.
  - Gemini Google'ın kendi istemcisiyle (`langchain-google-genai`) kurulur. NEDEN: Gemini 3
    araç çağrısından sonraki turda modelin "düşünce imzası"nı (thought_signature) geri ister;
    OpenAI uyumlu uçta ChatOpenAI bu imzayı taşımıyor → her çok turlu araç sohbeti 400
    dönüyordu (2026-12-01 ölçümü). Düşünmeyi kapatmak Gemini 3'te mümkün değil; 2.5
    modelleri yeni hesaplara kapalı. Google istemcisi imzayı mesajda taşıyor.
  - Sıra LangChain `with_fallbacks` ile kurulur: ilki hata verirse (kota 429, 5xx, zaman
    aşımı) sıradakine geçilir. Anahtarı boş olan sağlayıcı sıraya hiç girmez; yalnız
    OPENAI_API_KEY varsa davranış eskisinin aynısıdır.
  - Ücretsiz sağlayıcıda yeniden deneme YOK (max_retries=0): kota dolunca yeniden denemek
    yalnız bekletir; hemen sıradakine geçilir.
  - Kota hatası (429) alan sağlayıcı bir süre "dolu" işaretlenir ve sıradan çıkarılır →
    kota bitmişken her soruda boşuna bir istek atılmaz. İşaret süreç belleğinde (tek
    chatbot süreci); süreç yeniden başlarsa ilk istekte kendiliğinden yeniden öğrenilir.

EMBEDDING DEĞİŞMEZ: RAG vektörleri OpenAI embedding'iyle üretildi; embedding modelini
değiştirmek Chroma'daki tüm vektörlerin yeniden üretilmesini gerektirirdi. Yalnız SOHBET
modeli sıralanır.

İZLEME (admin paneli): her LLM çağrısı ve her bitmiş soru, cevabı hangi sağlayıcı verdiyse
onun adına Cache Redis'te günlük sayılır: `llm:gun:{YYYYMMDD}:{saglayici}:{alan}`
(alan: cagri · hata · kota · soru). 120 gün tutulur. Redis yoksa sayaç sessizce atlanır;
sohbet asla sayaç yüzünden bozulmaz.
"""

from __future__ import annotations

import logging
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from services.chatbot.config import settings
from shared import cache

log = logging.getLogger("chatbot.saglayici")

SIRA = ("gemini", "groq", "gpt")
_TABAN_URL = {
    "groq": "https://api.groq.com/openai/v1",
    "gpt": None,   # OpenAI varsayılanı
}
ALANLAR = ("cagri", "hata", "kota", "soru")
_SAYAC_TTL = 120 * 24 * 60 * 60
_ISTANBUL = timezone(timedelta(hours=3))

# Kota işareti: sağlayıcı → bu monotonic ana kadar sıradan çıkarılır.
_dolu_bitis: dict[str, float] = {}
_KISA_DOLU_S = 120          # dakikalık sınır (RPM/TPM)
_UZUN_DOLU_S = 60 * 60      # günlük sınır (RPD/TPD) — mesajda "day"/"daily" geçiyorsa

# Bu sorunun cevabını en son hangi sağlayıcı üretti (sor/sor_akis başında kurulur).
# Değer bir sözlük: callback'ler ayrı görevlerde çalışsa da aynı nesneyi günceller.
_SORU: ContextVar[dict | None] = ContextVar("chef_soru_saglayici", default=None)


def _anahtar(ad: str) -> str | None:
    return {"gemini": settings.gemini_api_key, "groq": settings.groq_api_key,
            "gpt": settings.openai_api_key}[ad]


def _model_adi(ad: str) -> str:
    return {"gemini": settings.gemini_model, "groq": settings.groq_model, "gpt": settings.chat_model}[ad]


def tanimli() -> list[str]:
    """Anahtarı tanımlı sağlayıcılar, sıra korunarak."""
    return [ad for ad in SIRA if _anahtar(ad)]


def mevcut() -> tuple[str, ...]:
    """Şu an kullanılabilir sağlayıcılar: tanımlı ve kota işareti olmayanlar.

    Hepsi işaretliyse işaretler yok sayılır (hiç sağlayıcısız kalmaktansa denemek iyidir)."""
    simdi = time.monotonic()
    hepsi = tanimli()
    uygun = tuple(ad for ad in hepsi if _dolu_bitis.get(ad, 0) <= simdi)
    return uygun or tuple(hepsi)


def _kota_hatasi_mi(hata: BaseException) -> bool:
    durum = (getattr(hata, "status_code", None) or getattr(hata, "code", None)
             or getattr(getattr(hata, "response", None), "status_code", None))
    return durum == 429 or type(hata).__name__ == "RateLimitError" or "RESOURCE_EXHAUSTED" in str(hata)


def _gun(an: datetime | None = None) -> str:
    return (an or datetime.now(_ISTANBUL)).strftime("%Y%m%d")


async def _say(ad: str, alan: str) -> None:
    client = cache.get_cache()
    if client is None:
        return
    anahtar = f"llm:gun:{_gun()}:{ad}:{alan}"
    try:
        pipe = client.pipeline()
        pipe.incr(anahtar)
        pipe.expire(anahtar, _SAYAC_TTL)
        await pipe.execute()
    except Exception as e:     # sayaç asla sohbeti bozmasın
        log.debug("llm sayaci yazilamadi: %s", e)


class _Izleyici(AsyncCallbackHandler):
    """Bir sağlayıcının çağrılarını sayar; kota hatasında sağlayıcıyı bir süre sıradan çıkarır."""

    def __init__(self, ad: str):
        self.ad = ad

    async def on_llm_end(self, response, **kwargs) -> None:
        tur = _SORU.get()
        if tur is not None:
            tur["son"] = self.ad
        await _say(self.ad, "cagri")

    async def on_llm_error(self, error: BaseException, **kwargs) -> None:
        await _say(self.ad, "hata")
        # Sıradakine geçildi; neden geçildiği görünsün (kota mı, istek biçimi mi, ağ mı).
        log.warning("%s hatasi (siradakine geciliyor): %s: %s", self.ad, type(error).__name__, str(error)[:400])
        if self.ad != "gpt" and _kota_hatasi_mi(error):
            metin = str(error).lower()
            sure = _UZUN_DOLU_S if ("day" in metin or "daily" in metin or "perday" in metin) else _KISA_DOLU_S
            _dolu_bitis[self.ad] = time.monotonic() + sure
            await _say(self.ad, "kota")
            log.warning("%s kotasi doldu; %d sn siradan cikarildi", self.ad, sure)


_modeller: dict = {}


def model(ad: str):
    if ad not in _modeller:
        ucretsiz = ad != "gpt"
        if ad == "gemini":
            _modeller[ad] = ChatGoogleGenerativeAI(
                model=_model_adi(ad), google_api_key=_anahtar(ad),
                max_retries=0, timeout=25, callbacks=[_Izleyici(ad)],
            )
            return _modeller[ad]
        _modeller[ad] = ChatOpenAI(
            model=_model_adi(ad),
            api_key=_anahtar(ad),
            base_url=_TABAN_URL.get(ad),
            # Ücretsizde yeniden deneme yok: hata → hemen sıradaki. GPT son halka, eskisi gibi dener.
            max_retries=0 if ucretsiz else 4,
            timeout=25 if ucretsiz else 45,
            stream_usage=True,
            callbacks=[_Izleyici(ad)],
        )
    return _modeller[ad]


def metin(icerik) -> str:
    """Mesaj içeriğini düz metne çevirir. Google istemcisi içeriği parça listesi olarak
    döndürür ([{"type": "text", "text": ...}, {"type": "thinking", ...}]); Chef düz metin
    bekliyor. Yalnız metin parçaları alınır (düşünce parçaları kullanıcıya gitmez)."""
    if isinstance(icerik, str):
        return icerik
    if isinstance(icerik, list):
        return "".join(p if isinstance(p, str) else (p.get("text") or "")
                       for p in icerik if isinstance(p, str) or (isinstance(p, dict) and p.get("type") == "text"))
    return "" if icerik is None else str(icerik)


def _duz_metin(cevap):
    """Gemini çıktısını düz metin içerikli AIMessage'a çevirir (imza additional_kwargs'ta kalır)."""
    if not isinstance(getattr(cevap, "content", ""), str):
        cevap = cevap.model_copy(update={"content": metin(cevap.content)})
    return cevap


def zincir(bagla=None, sira: tuple[str, ...] | None = None):
    """Sıradaki sağlayıcılardan fallback zinciri. `bagla(model)` → araç bağlanmış model."""
    sira = sira or mevcut()
    if not sira:
        raise RuntimeError("Hiçbir sohbet modeli anahtarı tanımlı değil (GEMINI/GROQ/OPENAI_API_KEY).")
    from langchain_core.runnables import RunnableLambda
    halkalar = []
    for ad in sira:
        h = bagla(model(ad)) if bagla else model(ad)
        if ad == "gemini":
            h = h | RunnableLambda(_duz_metin)
        halkalar.append(h)
    return halkalar[0] if len(halkalar) == 1 else halkalar[0].with_fallbacks(halkalar[1:])


# --- Soru başına kayıt -------------------------------------------------------------------
def soru_basladi() -> None:
    _SORU.set({})


async def soru_bitti() -> None:
    """Cevabı hangi sağlayıcı verdiyse onun 'soru' sayacı bir artar."""
    tur = _SORU.get()
    if tur and tur.get("son"):
        await _say(tur["son"], "soru")


# --- Admin istatistiği -------------------------------------------------------------------
async def istatistik(gun: int) -> dict:
    """Son `gun` günün sağlayıcı başına günlük sayaçları + toplamlar."""
    bugun = datetime.now(_ISTANBUL)
    gunler = [_gun(bugun - timedelta(days=i)) for i in range(gun - 1, -1, -1)]
    anahtarlar = [f"llm:gun:{g}:{ad}:{alan}" for g in gunler for ad in SIRA for alan in ALANLAR]
    client = cache.get_cache()
    degerler: list = [None] * len(anahtarlar)
    if client is not None:
        try:
            degerler = await client.mget(anahtarlar)
        except Exception as e:
            log.warning("llm istatistigi okunamadi: %s", e)
    it = iter(int(v or 0) for v in degerler)
    gunluk = []
    toplam = {ad: dict.fromkeys(ALANLAR, 0) for ad in SIRA}
    for g in gunler:
        satir = {"gun": f"{g[:4]}-{g[4:6]}-{g[6:]}", "saglayicilar": {}}
        for ad in SIRA:
            s = {alan: next(it) for alan in ALANLAR}
            satir["saglayicilar"][ad] = s
            for alan in ALANLAR:
                toplam[ad][alan] += s[alan]
        gunluk.append(satir)
    simdi = time.monotonic()
    return {
        "gun": gun,
        "sira": list(SIRA),
        "tanimli": tanimli(),
        "modeller": {ad: _model_adi(ad) for ad in SIRA},
        "kota_dolu": {ad: max(0, round(_dolu_bitis.get(ad, 0) - simdi)) for ad in SIRA},
        "toplam": toplam,
        "gunluk": gunluk,
    }
