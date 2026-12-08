"""
Chatbot istek/yanıt modelleri (pydantic).

v1'DEN FARK — `sender_id` KALDIRILDI:
  v1'de istek gövdesinde `sender_id` vardı ve uç, token'daki kimlikle eşleşiyor mu
  diye bakıp eşleşmezse 403 dönüyordu. Bu, istemcinin kendi kimliğini tekrar
  bildirmesi demek — gereksiz ve hataya açık. v2'de kimlik YALNIZCA doğrulanmış
  token'dan (`sub`) okunur; istemcinin söylediğine bakılmaz.
"""

from typing import Any, Literal, Optional

from uuid import UUID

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
    # Figma 48 "Tadım'a sor": işletme sayfasından açılan sohbet bu işletmeyle sınırlanır.
    isletme_id: Optional[UUID] = None


class PromptResponse(BaseModel):
    """Mobil bu yanıta göre ekran çizer.

    `type` hangi kartın çizileceğini söyler, `data` kartların içeriğidir,
    `text` ise kullanıcıya gösterilecek sohbet balonudur.
    """
    type: Literal[
        "text", "category_list", "food_list", "business_list",
        "city_list", "comparison_food", "comparison_business", "error",
        # Chef v2 eylem kartları (#88). Eski istemci bilinmeyen tipte kart çizmez, metni gösterir.
        "rezervasyon_taslak", "rezervasyon_listesi", "cekilis_listesi", "firsat_listesi",
        "aksam_plani", "isletme_ozet", "menu_performans", "kampanya_taslak", "karar_taslak",
    ]
    text: Optional[str] = None
    data: list[Any] = []
    used_tools: list[str] = []
    # Sonraki soruda geri gönderilecek sohbet kimliği (isteğe bağlı alan; eski istemci yok sayar).
    sohbet_id: Optional[str] = None
    # Chef v2 durum ekranları (hafiza/chef-v2.md §19). `type` enum'una eklenmedi: eski istemci
    # bilinmeyen bir type'ta kart çizemezdi; ayrı alan olunca yok sayar.
    #   kapsam_disi → soru yemek/uygulama dışında; nazik ret + konuya dönüş ekranı
    #   bos         → araç çalıştı ama sonuç yok; "neden boş + alternatif çipler" ekranı
    durum: Optional[Literal["kapsam_disi", "bos"]] = None
    # Saatlik soru kotası: son 3 soruda uyarı, dolunca kota ekranı (yenilenme_s ile).
    kota: Optional["KotaOut"] = None
    # Chef v2 kalıcı hafıza (§23): mobil ilk tanışmada rıza sorar (soruldu=false), Defter'de gösterir.
    hafiza: Optional["HafizaOut"] = None
    # cekilis_listesi kartında kazanılan kuponlar (Figma 33).
    kuponlar: Optional[list[Any]] = None


class HafizaOut(BaseModel):
    acik: bool
    soruldu: bool


class KotaOut(BaseModel):
    limit: int
    kalan: int                 # bu saatlik pencerede kalan taban hak
    yenilenme_s: int
    bonus: int = 0             # kasa / reklamla gelen ek hak (24 sa geçerli)
    toplam: int = 0            # kalan + bonus — ekranda gösterilen sayı


class TranscribeResponse(BaseModel):
    text: str


class SpeakRequest(BaseModel):
    """#62 — TTS. `PromptRequest.prompt` ile AYNI üst sınır: chatbot'un kendi cevabı zaten
    bu uzunluğun altında üretiliyor, sınır burada da tutarlı olsun diye tekrarlandı
    (maliyet/kötüye kullanım sınırı — keyfi uzun bir metin okutma isteği değil)."""
    text: str = Field(min_length=1, max_length=2000)
    # Okuma hızı (OpenAI TTS `speed`). Tasarımdaki 1,25× düğmesi; aralık dinlenebilir sınırda tutuldu.
    hiz: float = Field(default=1.0, ge=0.5, le=2.0)


PromptResponse.model_rebuild()
