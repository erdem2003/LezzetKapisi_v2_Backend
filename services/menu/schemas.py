"""
Menu istek/yanıt modelleri (pydantic v2).

NOT: business_id İSTEKTE ALINMAZ — kimin menüsü olduğu token'daki sub'dan gelir
(başkasının menüsüne öğe eklenmesin diye). Oynak istatistikler (yıldız/yorum) BU
modellerde YOK — onlar menu_stats tablosunda; menu_items yalnızca SABİT veriyi taşır.
"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


# #11 — Gecerli diyet etiketleri. Repository'deki GECERLI_DIYET_ETIKETLERI ve DB'deki
# CHECK ile AYNI liste; uc yerde de zorlaniyor:
#   sema     -> kullaniciya duzgun 422 mesaji (500 degil)
#   DB CHECK -> uygulama atlansa bile veri bozulmaz
#   repo     -> filtre ucunda gecersiz etiketi erken yakala
DIYET_ETIKETLERI = frozenset({
    "vejetaryen", "vegan", "glutensiz", "laktozsuz",
    "helal", "aci", "findik_iceriyor", "deniz_urunu",
})


def _diyet_dogrula(v):
    """Gecersiz etiketi ACIKCA soyle. Sessizce dusurmek daha kotu olurdu: isletme
    "glutensiz" yazdigini sanip etiketsiz kalirdi ve alerjik kullanici yaniltilirdi."""
    if v is None:
        return v
    gecersiz = set(v) - DIYET_ETIKETLERI
    if gecersiz:
        raise ValueError(
            f"Gecersiz diyet etiketi: {', '.join(sorted(gecersiz))}. "
            f"Gecerli olanlar: {', '.join(sorted(DIYET_ETIKETLERI))}"
        )
    return v



# ---- İstekler --------------------------------------------------------------

class MenuItemCreate(BaseModel):
    """Menü öğesi ekle — POST /menu-api/menu. category_ids client'ın YOLO'dan aldığı cls listesi."""
    food_name: str = Field(min_length=1, max_length=120)
    food_description: str | None = Field(default=None, max_length=1000)
    food_price: float = Field(ge=0)
    food_photo_url: str | None = Field(default=None, max_length=500)   # Media (GCS) URL'i
    category_ids: list[int] = Field(default_factory=list)              # food_categories.food_id (YOLO)

    # #11 — Diyet / alerjen etiketleri.
    # ⚠️ YALNIZCA İŞLETME GİRER. LLM çıkarımı BİLEREK YOK: yanlış etiket alerjik
    # kullanıcı için TEHLİKELİ. "Muhtemelen glutensiz" diye bir şey yoktur.
    # Sözlük DB'de CHECK ile de kapalı — serbest metin ("glutensiz"/"GLUTENSIZ")
    # üç ayrı değer üretip filtreyi sessizce yanıltırdı.
    diet_tags: list[str] = Field(default_factory=list)
    @field_validator("diet_tags")
    @classmethod
    def _etiket_kontrol(cls, v):
        return _diyet_dogrula(v)


class StarRequest(BaseModel):
    """Yemeğe yıldız ver — POST /menu-api/menu/{id}/star. 0–5 arası (menu_stars CHECK ile aynı)."""
    star_value: float = Field(ge=0, le=5)


class PricePerformanceRequest(BaseModel):
    """Yemeğe fiyat/performans ver — POST /menu-api/menu/{id}/price-performance.
    0–10 arası (price_performance CHECK ile aynı)."""
    price_performance_value: float = Field(ge=0, le=10)

    @field_validator("price_performance_value")
    @classmethod
    def _yuvarla(cls, v: float) -> float:
        # Test raporu #12: mobil Slider kayan nokta artığı gönderiyordu (7 → 7.000000476…),
        # ortalamalar da bu artığı taşıyordu. Ölçek tam sayı adımlı; 1 ondalığa yuvarlamak
        # artığı siler, ileride yarım adım (7.5) gelirse de korur. Eski APK'lara karşı koruma.
        return round(v, 1)


class CommentCreate(BaseModel):
    """Yemeğe yorum yaz — POST /menu-api/menu/{id}/comment."""
    comment: str = Field(min_length=1, max_length=2000)

    # #7 — Media Service'ten dönen GCS URL'leri (dosya buradan geçmez).
    photo_urls: list[str] = Field(default_factory=list, max_length=3)

class ClassifyRequest(BaseModel):
    """NLP Worker'ın internal yazma isteği — yorumun BERT etiket indeksleri (0–7)."""
    labels: list[int]


class CommentVoteRequest(BaseModel):
    """#2 — yorum faydalılık oyu. +1 faydalı, -1 faydasız, 0 = oyu geri çek."""
    vote: int = Field(ge=-1, le=1)


class ReportCreate(BaseModel):
    """#3 — yorumu bildir."""
    reason: str = Field(min_length=3, max_length=300)


class ResolveReportRequest(BaseModel):
    """#3 — moderasyon kararı (internal)."""
    status: str = Field(pattern="^(reviewed|removed)$")


class MenuItemUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    food_name: str | None = Field(default=None, min_length=1, max_length=120)
    food_description: str | None = Field(default=None, max_length=1000)
    food_price: float | None = Field(default=None, ge=0)
    food_photo_url: str | None = Field(default=None, max_length=500)
    category_ids: list[int] | None = None
    active: bool | None = None


# ---- Yanıtlar --------------------------------------------------------------

    # #11 — Diyet / alerjen etiketleri.
    # ⚠️ YALNIZCA İŞLETME GİRER. LLM çıkarımı BİLEREK YOK: yanlış etiket alerjik
    # kullanıcı için TEHLİKELİ. "Muhtemelen glutensiz" diye bir şey yoktur.
    # Sözlük DB'de CHECK ile de kapalı — serbest metin ("glutensiz"/"GLUTENSIZ")
    # üç ayrı değer üretip filtreyi sessizce yanıltırdı.
    diet_tags: list[str] | None = None
    @field_validator("diet_tags")
    @classmethod
    def _etiket_kontrol(cls, v):
        return _diyet_dogrula(v)


class MenuItemOut(BaseModel):
    """Menü öğesi. SABİT alanlar + menu_stats'tan gelen OYNAK istatistikler.

    İstatistikler menu_items ile aynı satırda tutulmaz (menu_stats, 1:1). Router bunları
    her istekte TAZE çekip ekler (cache'lenen sabit veriye bindirilir). Öğe hiç
    değerlendirilmediyse varsayılan 0'lar döner (count_star == 0 → 'henüz değerlendirilmedi')."""
    menu_id: UUID
    business_id: UUID
    food_name: str
    food_description: str | None
    food_price: float
    food_photo_url: str | None
    category_ids: list[int]
    active: bool
    created_at: datetime
    updated_at: datetime
    # --- Oynak istatistikler (menu_stats; cache'lenmez, her istekte taze) ---
    average_star: float = 0
    count_star: int = 0
    average_price_performance: float = 0
    count_price_performance: int = 0
    count_command: int = 0
    # NLP duygu dağılımı: [kötü, iyi, belirsiz] (menu_statistic; sınıflandırılmamışsa [0,0,0]).
    menu_statistic: list[int] = [0, 0, 0]

    # --- #49: kademeli güven ---
    average_star_verified: float = 0
    count_star_verified: int = 0
    average_price_performance_verified: float = 0
    count_price_performance_verified: int = 0
    count_command_verified: int = 0
    display_star: float | None = None
    display_star_count: int = 0
    display_star_source: str = "none"

    # #11 — Diyet / alerjen etiketleri.
    # ⚠️ YALNIZCA İŞLETME GİRER. LLM çıkarımı BİLEREK YOK: yanlış etiket alerjik
    # kullanıcı için TEHLİKELİ. "Muhtemelen glutensiz" diye bir şey yoktur.
    # Sözlük DB'de CHECK ile de kapalı — serbest metin ("glutensiz"/"GLUTENSIZ")
    # üç ayrı değer üretip filtreyi sessizce yanıltırdı.
    diet_tags: list[str] = Field(default_factory=list)

class FoodCategoryOut(BaseModel):
    """Yemek kategorisi (YOLO sözlüğü). food_id = YOLO cls + 1."""
    food_id: int
    food_name: str


class MyStarOut(BaseModel):
    """Kullanıcının BU yemeğe verdiği yıldız — GET .../{id}/my-star.
    star_value None → henüz oy vermemiş (mobil boş yıldız gösterir)."""
    star_value: float | None


class MyPricePerformanceOut(BaseModel):
    """Kullanıcının BU yemeğe verdiği fiyat/performans — GET .../{id}/my-price-performance.
    price_performance_value None → henüz oy vermemiş (mobil slider'ı orta değerde başlatır)."""
    price_performance_value: float | None


class CommentOut(BaseModel):
    """Yemek yorumu (herkese açık listede döner). labels/classified NLP'nin iç alanları —
    dışarı verilmez; UI metni + yazarı (sender_id) + tarihi gösterir."""
    comment_id: UUID
    sender_id: UUID
    comment: str
    created_at: datetime
    # --- #2: faydalılık oyu (liste ucunda dolar; yeni yazılan yorumda 0) ---
    helpful_up: int = 0
    helpful_down: int = 0
    helpful_score: int = 0
    my_vote: int | None = None

    # --- #49: kademeli güven (business tarafıyla aynı sözleşme) ---
    # 0 doğrulanmamış · 1 konum · 2 QR+konum. Karar business servisinde verilir.
    verification_level: int = 0
    verified_at_location: bool = False   # işletme tarafıyla aynı ad (mobil tek bileşen kullansın)
    check_in_id: UUID | None = None
    # #7 · #22
    photo_urls: list[str] = Field(default_factory=list)
    edited_at: datetime | None = None

class PriceChangeOut(BaseModel):
    """#24 — bir öğenin fiyat değişimi.

    change_pct None → o pencerede kayıt yok. "Zam yok" DEĞİL, "bilinmiyor" demektir;
    mobil bu durumda hiçbir şey göstermez (uydurmaz)."""
    menu_id: UUID
    days: int
    old_price: float | None = None
    current_price: float | None = None
    change_pct: float | None = None
    change_count: int = 0


class PriceIndexOut(BaseModel):
    """#24 — bölgesel fiyat endeksi. count=0 → o bölge/kategori için yeterli veri yok.

    item_diff_pct: sorulan öğenin bölge ortalamasına göre farkı
    ("bu işletme %14 üstünde")."""
    category_id: int
    city: str | None = None
    district: str | None = None
    count: int
    average_price: float | None = None
    median_price: float | None = None
    min_price: float | None = None
    max_price: float | None = None
    item_price: float | None = None
    item_diff_pct: float | None = None


class CommentEditRequest(BaseModel):
    """#22 — Yemek yorumu düzenleme (business tarafıyla aynı sözleşme).

    photo_urls None ise mevcut fotoğraflar KORUNUR; boş liste silinmesini ister."""

    comment: str = Field(min_length=1, max_length=2000)
    photo_urls: list[str] | None = Field(default=None, max_length=3)


# --- #25: menuyu kameraya tut ------------------------------------------------


class MenuMatchRequest(BaseModel):
    """OCR'dan gelen metin satirlari.

    OCR MOBILDE yapiliyor (ML Kit, cihazda) — goruntu sunucuya HIC gelmiyor.
    Sebep: (a) gizlilik, fotograf cihazda kaliyor; (b) maliyet, gorsel islemeyi
    sunucuya tasimak yeni bir servis demekti; (c) hiz, cihazda anlik."""

    business_id: UUID
    # 40 satir: bir menu fotografindan cikan makul ust sinir. Sinirsiz birakmak
    # tek istekte binlerce metinle sorguyu sisirmeye acik birakirdi.
    lines: list[str] = Field(min_length=1, max_length=40)


class MenuMatchOut(BaseModel):
    """Eslesen yemek + hangi OCR metnine karsilik geldigi + guven skoru.

    ⚠️ skor ISTEMCIYE DE gonderiliyor: mobil dusuk skorlu eslesmeyi daha soluk
    gosterebilsin. "Emin degiliz" demek, yanlis eslesmeyi kesin gibi sunmaktan iyidir."""

    ocr_metni: str
    skor: int
    menu: MenuItemOut


# --- internal: chatbot artık menu_db'ye DOĞRUDAN bağlanmıyor -----------------
# Bu şemalar chatbot'un eski (chatbot_ro ile salt okuduğu) alanlarıyla AYNI şekli
# taşır — karşı taraf yalnızca bağlantı yöntemini (SQL → HTTP) değiştiriyor.


class InternalFoodOut(BaseModel):
    """İÇ UÇ yanıtı — GET /menu-api/internal/foods. Stats (average_star vb.) SORGUDA
    hazır bindirilmiş döner; ayrı bir çağrıya gerek yok (chatbot tek istekte alır)."""
    menu_id: UUID
    business_id: UUID
    food_name: str
    food_description: str | None
    food_price: float
    food_photo_url: str | None
    category_ids: list[int]
    active: bool
    average_star: float = 0
    count_star: int = 0
    average_price_performance: float = 0
    count_command: int = 0


class InternalTasteProfileOut(BaseModel):
    """İÇ UÇ — GET /menu-api/internal/users/{id}/taste-profile (#14 kişiselleştirme)."""
    toplam_oy: int
    ortalama_verilen_puan: float | None = None
    begendigi_kategoriler: list[dict] = Field(default_factory=list)


class InternalTriedFoodOut(BaseModel):
    """İÇ UÇ — GET /menu-api/internal/users/{id}/tried-foods listesindeki tek öğe."""
    menu_id: UUID
    business_id: UUID
    food_name: str
    food_price: float
    verdigi_puan: float


class OneriOut(MenuItemOut):
    """#37 "Senin için" önerisi — menü öğesi + Chef v2 skor ve gerekçe (isteğe bağlı alanlar;
    eski istemci yok sayar). Gerekçe skor bileşenlerinden üretilir, LLM uydurmaz."""
    skor: float | None = None
    gerekce: list[str] = []


class OneriGeriBildirimIn(BaseModel):
    """Chef v2 — "Daha çok böyle" (begen) / "Bana göre değil" (begenme + neden)."""
    menu_id: UUID
    tur: Literal["begen", "begenme"]
    neden: Literal["uzak", "pahali", "mutfak", "gittim"] | None = None

    @model_validator(mode="after")
    def _neden_yalniz_begenmede(self):
        if self.tur == "begen" and self.neden is not None:
            raise ValueError("'Daha çok böyle' için neden verilmez.")
        return self


class InternalRecommendationOut(BaseModel):
    """İÇ UÇ — GET /menu-api/internal/users/{id}/recommendations listesindeki tek öğe.
    #37'nin ("Senin için") sunucu tarafındaki repository fonksiyonu (recommend_for_user)
    burada da kullanılır; chatbot AYRI bir sorgu üretmez."""
    menu_id: UUID
    business_id: UUID
    food_name: str
    food_price: float
    average_star: float = 0
    count_star: int = 0
    # Chef v2 — öneri skoru ve gerekçe maddeleri (Chef "Neden bunlar?" bunları cümleye çevirir).
    skor: float | None = None
    gerekce: list[str] = []


class MenuLabelTrendPoint(BaseModel):
    """Bir haftanın etiket sayıları (işletme `LabelTrendPoint` ile birebir aynı alanlar)."""
    hafta: date
    yorum_adet: int
    hijyen: int
    kurye: int
    kotu_lezzet: int
    porsiyon: int
    eksik_urun: int
    fiyat_problemi: int
    genel_olumlu: int
    belirsiz: int


class MenuYorumAnaliziOut(BaseModel):
    """Ödüllü reklamla 24 saat açılan menü yorum analizi (işletme `YorumAnaliziOut`'un menü karşılığı)."""
    menu_id: UUID
    label_trend: list[MenuLabelTrendPoint]
    hafta: int
    acik_bitis: datetime
