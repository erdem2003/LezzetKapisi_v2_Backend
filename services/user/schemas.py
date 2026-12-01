"""
User istek/yanıt modelleri (pydantic v2).

NOT: user_id İSTEKTE ALINMAZ — kimin profili olduğu token'daki sub'dan gelir
(başkası adına profil oluşturulmasın diye). email de yok: tek kaynağı auth_db.credentials.
username_lower iç alandır (repo türetir; benzersizlik + arama) — dışarı verilmez.
"""

from datetime import datetime
from uuid import UUID

from typing import Literal

from pydantic import BaseModel, Field, model_validator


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


# ---- Ödüllü reklam (AdMob rewarded) ----------------------------------------
# Sözleşme mobil ile SABİT: alan adları shared/odul.durum()'un döndüğü sözlükle birebir.

class OdulKrediDurum(BaseModel):
    bonus: int                  # şu an harcanabilir bonus kredi (24 saatte biter)
    gunluk_kalan: int | None    # bugün kaç reklam daha ödül verir — None: sınırsız


class OdulAnalizDurum(BaseModel):
    gunluk_kalan: int | None


class OdulKasaDurum(BaseModel):
    acilabilir: bool


class OdulDurumOut(BaseModel):
    """GET /user-api/odul/durum — mobilin "reklam izle" kartlarını çizdiği tek gövde."""
    chatbot: OdulKrediDurum
    tts: OdulKrediDurum
    yorum_analizi: OdulAnalizDurum
    gunluk_kasa: OdulKasaDurum
    foto_ara: OdulKrediDurum
    karar: OdulKrediDurum
    menu_analizi: OdulAnalizDurum
    bugun_toplam: int
    # Sunucu istemci talebini kabul ediyor mu? true ise mobil SSV'yi beklemeden
    # /odul/talep çağırır; false ise ödül yalnız Google'ın callback'iyle gelir.
    istemci_talebi: bool


class OdulTalepRequest(BaseModel):
    """POST /user-api/odul/talep. Kimlik gövdede YOK — ödül token'daki sub'a yazılır."""
    tur: Literal["chatbot", "tts", "gunluk_kasa", "yorum_analizi", "foto_ara", "karar", "menu_analizi"]
    hedef_id: UUID | None = None
    # İstemcinin reklam gösterimi başına ürettiği anahtar: aynı gösterim iki kez
    # ödül vermesin (idempotentlik). Uzunluk sınırı Redis anahtarını sınırlı tutar.
    reklam_islem_id: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def _hedef_zorunlu(self):
        # 422: hedefsiz bir analiz kilidi hangi işletmeyi açacağını bilemez.
        if self.tur in ("yorum_analizi", "menu_analizi") and self.hedef_id is None:
            raise ValueError(f"{self.tur} için hedef_id zorunlu.")
        return self


class OdulTalepOut(BaseModel):
    tur: str
    verildi: bool               # false → aynı reklam_islem_id daha önce işlenmiş
    durum: OdulDurumOut


# ---------------------------------------------------------------------------
# Chef v2 kalıcı hafıza (chef-v2.md §23)
# ---------------------------------------------------------------------------
class ChefHafizaIn(BaseModel):
    acik: bool


class ChefBilgiIn(BaseModel):
    """Kullanıcının Defter'e elle eklediği bilgi. Hassasiyet (alerji vb.) YALNIZ böyle girer."""
    tur: Literal["tercih", "hassasiyet", "not"]
    metin: str = Field(min_length=1, max_length=200)


class ChefTadimBilgiIn(BaseModel):
    """Chef'in sohbetten çıkardığı tercih (iç uç). Hassasiyet çıkaramaz (KVKK)."""
    tur: Literal["tercih", "not"]
    metin: str = Field(min_length=1, max_length=200)


class ChefBilgiOut(BaseModel):
    bilgi_id: UUID
    tur: str
    metin: str
    kaynak: str
    created_at: datetime


class ChefDefterOut(BaseModel):
    acik: bool
    bilgiler: list[ChefBilgiOut]


class ChefSohbetOut(BaseModel):
    sohbet_id: str
    baslik: str
    ozet: str | None = None
    created_at: datetime
    son_mesaj_at: datetime
    mesaj_sayisi: int = 0


class ChefMesajOut(BaseModel):
    rol: str
    metin: str
    kartlar: str | None = None
    created_at: datetime


class ChefTurIn(BaseModel):
    soru: str = Field(min_length=1, max_length=2000)
    cevap: str = Field(max_length=8000)
    kartlar: str | None = Field(default=None, max_length=1000)


class ButceModu(BaseModel):
    """#33 Bütçe modu: açıkken Keşfet ve Chef üst fiyatı aşan yemekleri önermez."""
    acik: bool
    ust_fiyat: int = Field(default=150, ge=20, le=5000)
