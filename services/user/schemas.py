"""
User istek/yanıt modelleri (pydantic v2).

NOT: user_id İSTEKTE ALINMAZ — kimin profili olduğu token'daki sub'dan gelir
(başkası adına profil oluşturulmasın diye). email de yok: tek kaynağı auth_db.credentials.
username_lower iç alandır (repo türetir; benzersizlik + arama) — dışarı verilmez.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ---- İstekler --------------------------------------------------------------

class UserCreate(BaseModel):
    """Kişiselleştirme (profil tamamlama) — POST /user-api/users.

    Zorunlu: username. profile_photo opsiyonel (yoksa istemci varsayılan avatar gösterir).
    gender opsiyonel. Alanlar mobil sihirbazla da uyumlu; doğrudan HTTP çağrılarında da
    aynı kural dayatılır (frontend ≠ tek kapı).
    """
    username: str = Field(min_length=2, max_length=40)
    gender: str | None = Field(default=None, max_length=20)
    profile_photo: str | None = Field(default=None, max_length=500)   # Media (GCS) URL
    city: str | None = Field(default=None, pattern=r"^\d{2}$")         # il plakası "06" (opsiyonel)


class UserUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    username: str | None = Field(default=None, min_length=2, max_length=40)
    gender: str | None = Field(default=None, max_length=20)
    profile_photo: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, pattern=r"^\d{2}$")


# ---- Yanıtlar --------------------------------------------------------------

class UserOut(BaseModel):
    """Kullanıcı profili yanıtı. username_lower iç alandır, dışarı verilmez."""
    user_id: UUID
    username: str
    gender: str | None
    profile_photo: str | None
    city: str | None             # il plakası; adı istemci /geo/cities'ten çözer
    created_at: datetime
    updated_at: datetime


class UserSearchOut(BaseModel):
    """Arama sonucu — YALNIZCA herkese acik alanlar (Faz 8).

    gender/created_at DONMEZ: arama sonucu tanimadigin kisileri listeler, orada
    profilin tamamini sermek gereksiz bir ifsa olurdu."""
    user_id: UUID
    username: str
    profile_photo: str | None


class FavoriteRequest(BaseModel):
    """#5 — favoriye ekle. target_type: 'business' | 'menu'."""
    target_type: str = Field(pattern="^(business|menu)$")
    target_id: UUID


class FavoriteOut(BaseModel):
    """Favori kaydı. Hedefin ADI/FOTOĞRAFI burada YOK — o veri başka servislerde
    (database-per-service). Mobil id'leri ilgili servisin /batch ucundan çözer."""
    target_type: str
    target_id: UUID
    created_at: datetime


class IsFavoriteOut(BaseModel):
    """Tek hedef favoride mi (detay ekranı açılışında kalbi doldurmak için)."""
    is_favorite: bool


# --- #34 · #10: kullanici istatistigi ve rozetler ---------------------------


class RozetOut(BaseModel):
    kod: str
    ad: str
    aciklama: str
    kazanildi: bool
    ilerleme: int
    hedef: int


class UserStatsOut(BaseModel):
    """Profil ekranini dolduran sayilar.

    `eksik_kaynak`: hangi servisten veri ALINAMADI. Sessizce sifir gostermek yerine
    bunu soylemek onemli — kullanici "42 yorumum vardi, 0 gorunuyor" dedi diye
    veri kaybi sanmasin."""

    toplam_yorum: int = 0
    toplam_oy: int = 0
    toplam_fiyat_performans: int = 0
    ortalama_verilen_puan: float | None = None
    farkli_ilce: int = 0
    dogrulanmis_oy: int = 0
    en_cok_puanlanan_kategori: str | None = None
    seviye: int = 1
    seviye_adi: str = "Yeni"
    rozetler: list[RozetOut] = []
    eksik_kaynak: list[str] = []


# --- #6: paylasilabilir koleksiyon ------------------------------------------


class CollectionCreate(BaseModel):
    """Kullanici listesi ("Ankara'da 10 TL'ye kahvalti").

    is_public VARSAYILAN FALSE: paylasim kullanicinin ACIK karari olmali.
    "Yanlislikla herkese acik" bir gizlilik kazasidir."""

    title: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    is_public: bool = False


class CollectionUpdate(BaseModel):
    """Kismi guncelleme: verilmeyen alan DEGISMEZ (repository'de COALESCE)."""

    title: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    is_public: bool | None = None


class CollectionItemIn(BaseModel):
    target_type: str = Field(pattern="^(business|menu)$")
    target_id: UUID
    note: str | None = Field(default=None, max_length=280)


class CollectionItemOut(BaseModel):
    target_type: str
    target_id: UUID
    note: str | None = None
    position: int
    added_at: datetime


class CollectionOut(BaseModel):
    collection_id: UUID
    owner_id: UUID
    title: str
    description: str | None = None
    is_public: bool
    created_at: datetime
    updated_at: datetime
    item_count: int = 0


class CollectionDetailOut(CollectionOut):
    """Detay: ogeler SIRAYLA. Isletme/menu DETAYI burada YOK — baska DB'lerde;
    mobil onlari kendi toplu uclarindan ceker (favorites deseninin aynisi)."""

    items: list[CollectionItemOut] = []


class ReorderIn(BaseModel):
    """Yeniden siralama. Siralama koleksiyonun anlaminin parcasi."""

    items: list[CollectionItemIn]
