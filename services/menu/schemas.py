"""
Menu istek/yanıt modelleri (pydantic v2).

NOT: business_id İSTEKTE ALINMAZ — kimin menüsü olduğu token'daki sub'dan gelir
(başkasının menüsüne öğe eklenmesin diye). Oynak istatistikler (yıldız/yorum) BU
modellerde YOK — onlar menu_stats tablosunda; menu_items yalnızca SABİT veriyi taşır.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ---- İstekler --------------------------------------------------------------

class MenuItemCreate(BaseModel):
    """Menü öğesi ekle — POST /menu-api/menu. category_ids client'ın YOLO'dan aldığı cls listesi."""
    food_name: str = Field(min_length=1, max_length=120)
    food_description: str | None = Field(default=None, max_length=1000)
    food_price: float = Field(ge=0)
    food_photo_url: str | None = Field(default=None, max_length=500)   # Media (GCS) URL'i
    category_ids: list[int] = Field(default_factory=list)              # food_categories.food_id (YOLO)


class StarRequest(BaseModel):
    """Yemeğe yıldız ver — POST /menu-api/menu/{id}/star. 0–5 arası (menu_stars CHECK ile aynı)."""
    star_value: float = Field(ge=0, le=5)


class PricePerformanceRequest(BaseModel):
    """Yemeğe fiyat/performans ver — POST /menu-api/menu/{id}/price-performance.
    0–10 arası (price_performance CHECK ile aynı)."""
    price_performance_value: float = Field(ge=0, le=10)


class CommentCreate(BaseModel):
    """Yemeğe yorum yaz — POST /menu-api/menu/{id}/comment."""
    comment: str = Field(min_length=1, max_length=2000)


class ClassifyRequest(BaseModel):
    """NLP Worker'ın internal yazma isteği — yorumun BERT etiket indeksleri (0–7)."""
    labels: list[int]


class MenuItemUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    food_name: str | None = Field(default=None, min_length=1, max_length=120)
    food_description: str | None = Field(default=None, max_length=1000)
    food_price: float | None = Field(default=None, ge=0)
    food_photo_url: str | None = Field(default=None, max_length=500)
    category_ids: list[int] | None = None
    active: bool | None = None


# ---- Yanıtlar --------------------------------------------------------------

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
