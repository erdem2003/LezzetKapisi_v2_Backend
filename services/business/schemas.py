"""
Business istek/yanıt modelleri (pydantic v2).

FastAPI bu modellerle gelen JSON'u otomatik doğrular (kısa isim, geçersiz enlem/boylam,
fazla uzun adres... endpoint'e girmeden 422 döner).

NOT: business_id İSTEKTE ALINMAZ — kimin profili olduğu token'daki sub'dan gelir
(başkası adına profil oluşturulmasın diye). Aynı şekilde email de yok: e-postanın
tek kaynağı auth_db.credentials.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ---- İstekler --------------------------------------------------------------

class BusinessCreate(BaseModel):
    """Kişiselleştirme (profil tamamlama) — POST /business-api/businesses.

    Zorunlu: business_name + city + konum (latitude+longitude) + profile_photo.
    Konum haritadan pin ile (lat+lng birlikte), foto Media Service'ten dönen URL ile gelir.
    Bu alanlar mobilde de ⭐ zorunlu; burada da zorunlu kılınarak doğrudan HTTP
    çağrılarında (mobili atlayan istek) da AYNI kural dayatılır (frontend≠tek kapı).
    """
    business_name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    city: str = Field(min_length=1, max_length=2)                    # plaka kodu "06"
    district: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    latitude: float = Field(ge=-90, le=90)                           # haritadan pin — ZORUNLU (lng ile birlikte)
    longitude: float = Field(ge=-180, le=180)                        # haritadan pin — ZORUNLU (lat ile birlikte)
    profile_photo: str = Field(min_length=1, max_length=500)         # Media Service (GCS) URL'i — ZORUNLU


class StarRequest(BaseModel):
    """İşletmeye yıldız ver — POST /business-api/businesses/{id}/star. 0–5 arası (business_stars CHECK ile aynı)."""
    star_value: float = Field(ge=0, le=5)


class CommentCreate(BaseModel):
    """İşletmeye yorum yaz — POST /business-api/businesses/{id}/comment."""
    comment: str = Field(min_length=1, max_length=2000)


class ClassifyRequest(BaseModel):
    """NLP Worker'ın internal yazma isteği — yorumun BERT etiket indeksleri (0–7)."""
    labels: list[int]


class BusinessUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    business_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    city: str | None = Field(default=None, min_length=1, max_length=2)
    district: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    profile_photo: str | None = Field(default=None, max_length=500)


# ---- Yanıtlar --------------------------------------------------------------

class CityOut(BaseModel):
    """Geo: il (plaka + ad). /geo/cities listesi."""
    plate: str
    city_name: str


class DistrictOut(BaseModel):
    """Geo: ilçe (id + ad). /geo/districts?plate= listesi."""
    district_id: int
    district_name: str


class BusinessOut(BaseModel):
    """İşletme detay yanıtı. location (geography) iç alandır, dışarı verilmez;
    konum latitude/longitude olarak döner."""
    business_id: UUID
    business_name: str
    description: str | None
    city: str
    district: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    profile_photo: str | None
    average_star: float
    total_star: float
    count_star: int
    count_comments: int
    count_clicks: int
    labels: list[int]
    created_at: datetime


class BusinessNearbyOut(BusinessOut):
    """Yakınımdaki (nearby) yanıtı — BusinessOut + kullanıcıya UZAKLIK (metre).
    mesafe_m, PostGIS ST_Distance ile hesaplanır; arayüzde '1.2 km' olarak gösterilir."""
    mesafe_m: float


class MyStarOut(BaseModel):
    """Kullanıcının BU işletmeye verdiği yıldız — GET .../{id}/my-star.
    star_value None → kullanıcı henüz oy vermemiş (mobil boş yıldız gösterir)."""
    star_value: float | None


class CommentOut(BaseModel):
    """İşletme yorumu (herkese açık listede döner). labels/classified NLP'nin iç alanları —
    dışarı verilmez; UI metni + yazarı (sender_id) + tarihi gösterir."""
    comment_id: UUID
    sender_id: UUID
    comment: str
    created_at: datetime
