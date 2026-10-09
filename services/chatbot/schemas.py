"""
Chatbot istek/yanıt modelleri (pydantic).

v1'DEN FARK — `sender_id` KALDIRILDI:
  v1'de istek gövdesinde `sender_id` vardı ve uç, token'daki kimlikle eşleşiyor mu
  diye bakıp eşleşmezse 403 dönüyordu. Bu, istemcinin kendi kimliğini tekrar
  bildirmesi demek — gereksiz ve hataya açık. v2'de kimlik YALNIZCA doğrulanmış
  token'dan (`sub`) okunur; istemcinin söylediğine bakılmaz.
"""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)

    # Konum İSTEĞE BAĞLIDIR. Mobil konum iznini aldıysa gönderir; gönderirse
    # "yakınımdaki" soruları cevaplanabilir, göndermezse asistan şehir/ilçe sorar.
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)

    # Chef v2 oturum hafızası: önceki yanıttaki `sohbet_id` geri gönderilirse aynı sohbet
    # sürer. Gönderilmezse (eski istemci) yeni sohbet başlar — davranış eskisiyle aynı.
    sohbet_id: Optional[str] = Field(default=None, max_length=64)


class PromptResponse(BaseModel):
    """Mobil bu yanıta göre ekran çizer.

    `type` hangi kartın çizileceğini söyler, `data` kartların içeriğidir,
    `text` ise kullanıcıya gösterilecek sohbet balonudur.
    """
    type: Literal[
        "text", "category_list", "food_list", "business_list",
        "city_list", "comparison_food", "comparison_business", "error",
    ]
    text: Optional[str] = None
    data: list[Any] = []
    used_tools: list[str] = []
    # Sonraki soruda geri gönderilecek sohbet kimliği (isteğe bağlı alan; eski istemci yok sayar).
    sohbet_id: Optional[str] = None


class TranscribeResponse(BaseModel):
    text: str


class SpeakRequest(BaseModel):
    """#62 — TTS. `PromptRequest.prompt` ile AYNI üst sınır: chatbot'un kendi cevabı zaten
    bu uzunluğun altında üretiliyor, sınır burada da tutarlı olsun diye tekrarlandı
    (maliyet/kötüye kullanım sınırı — keyfi uzun bir metin okutma isteği değil)."""
    text: str = Field(min_length=1, max_length=2000)
