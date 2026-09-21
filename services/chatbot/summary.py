"""
#15 — Yorum özeti (LLM). "240 yorumu okumak isteyen yok."

NEREDE ÇALIŞIR: Chatbot servisinde. Sebep tek: OpenAI istemcisi ZATEN burada.
Ayrı bir "özet servisi" açmak, üçüncü bir yerde aynı anahtarı, aynı istemciyi ve aynı
hata yönetimini kurmak demekti — sıfır yeni bileşen ilkesine aykırı (faz2.md).

NE ZAMAN ÇALIŞIR — İSTEK YOLUNDA DEĞİL:
    yorum yazıldı → stream:comment → NLP Worker (BERT) → labels yazıldı
                                          └→ POST /chatbot/internal/summary/business/{id}
    Kullanıcı işletme sayfasını açtığında Business servisi yalnızca CACHE OKUR
    (`summary:business:{id}`) → LLM gecikmesi hiçbir kullanıcıyı bekletmez.

VERİYİ NEREDEN OKUR — F3'TEN SONRA: business servisinin `/business-api/internal/comments/{id}`
ucundan HTTP ile (mimari denetim; chatbot_ro'nun business_db'ye DOĞRUDAN bağlantısı
kapatıldı). Sorgu ZATEN vardı (br.recent_comments_for_summary), yalnızca HTTP zarfına
alındı — yeni SQL yok.

MALİYET FRENLERİ (her biri para demek):
  - En az MIN_YORUM yorum yoksa özet ÜRETİLMEZ (3 yorumu özetlemenin anlamı da yok).
  - Son özetten bu yana en az YENILEME_ESIGI yeni yorum gelmediyse yeniden ÜRETİLMEZ.
  - En fazla MAX_YORUM yorum modele gider (bağlam da maliyet).
"""

import logging

from shared import cache
from shared.internal_token import internal_headers

from services.chatbot import db
from services.chatbot.config import settings

log = logging.getLogger("chatbot.summary")

MIN_YORUM = 5           # bu sayının altında özet üretilmez
YENILEME_ESIGI = 5      # son özetten sonra bu kadar yeni yorum gelince tazelenir
MAX_YORUM = 60          # modele gönderilecek en fazla yorum
OZET_TTL = 30 * 24 * 60 * 60   # 30 gün: özet, yeni yorum gelmedikçe bayatlamaz

SISTEM_TALIMATI = (
    "Sen bir yemek değerlendirme platformunun özetleyicisisin. Sana bir işletmeye "
    "yazılmış kullanıcı yorumları verilecek. Bunları TÜRKÇE, en fazla 3 cümlede özetle.\n"
    "Kurallar:\n"
    "- Yorumlarda GEÇMEYEN hiçbir şey yazma; tahmin yürütme.\n"
    "- Önce sık övülen yönler, sonra sık şikâyet edilen yönler.\n"
    "- Tek bir yorumdaki uç bir iddiayı genel doğru gibi sunma.\n"
    "- İşletmeyi karalama ya da övme; kullanıcıyı bilgilendir.\n"
    "- Puan, yıldız ya da sayı uydurma."
)


def ozet_anahtari(business_id: str) -> str:
    """Business servisinin OKUDUĞU anahtarla birebir aynı olmalı
    (bkz. services/business/routers/businesses.py:_summary_key)."""
    return f"summary:business:{business_id}"


async def _yorumlari_al(business_id: str) -> list[str]:
    """En yeni GÖRÜNÜR yorumların metinleri — business servisinin internal ucundan."""
    resp = await db.business_http().get(
        f"/business-api/internal/comments/{business_id}",
        params={"limit": MAX_YORUM},
        headers=internal_headers(),
    )
    resp.raise_for_status()
    return resp.json()["comments"]


async def ozet_uret(business_id: str, zorla: bool = False) -> dict | None:
    """Özeti üretir ve cache'e yazar. Üretilmediyse None döner.

    zorla=True → eşik kontrolleri atlanır (elle tetikleme / test için).
    """
    yorumlar = await _yorumlari_al(business_id)
    if len(yorumlar) < MIN_YORUM:
        return None                       # anlamlı özet için yeterli veri yok

    anahtar = ozet_anahtari(business_id)
    mevcut = await cache.get_json(anahtar)
    if not zorla and mevcut:
        onceki = mevcut.get("based_on_comments", 0)
        if len(yorumlar) - onceki < YENILEME_ESIGI and len(yorumlar) < MAX_YORUM:
            return mevcut                 # yeterince yeni yorum yok → para harcama

    if not settings.openai_api_key:
        log.warning("OPENAI_API_KEY yok; ozet uretilmedi (business=%s)", business_id)
        return None

    metin = "\n".join(f"- {y}" for y in yorumlar)
    try:
        from openai import AsyncOpenAI

        istemci = AsyncOpenAI(api_key=settings.openai_api_key)
        yanit = await istemci.chat.completions.create(
            model=settings.chat_model,
            messages=[
                {"role": "system", "content": SISTEM_TALIMATI},
                {"role": "user", "content": metin},
            ],
            temperature=0.2,              # özet yaratıcılık değil sadakat ister
            max_tokens=220,
        )
        ozet = (yanit.choices[0].message.content or "").strip()
    except Exception as e:
        # Özet ikincil bir üründür: üretilemezse işletme sayfası yine çalışır.
        # Hata YUTULMAZ, çağırana bildirilir (worker retry edebilsin).
        log.error("Ozet uretilemedi (business=%s): %s", business_id, e)
        raise

    if not ozet:
        return None

    veri = {"summary": ozet, "based_on_comments": len(yorumlar)}
    await cache.set_json(anahtar, veri, OZET_TTL)
    log.info("Ozet uretildi: business=%s yorum=%d", business_id, len(yorumlar))
    return veri
