"""
Message servisi — pydantic şemaları (tek dosya, klasör değil: diğer servislerle aynı).

KİMLİK GÖVDEDEN ALINMAZ: `from_user`, `sender_id` gibi alanlar istekte yer almaz,
JWT'nin `sub` değerinden okunur. Aksi hâlde herkes herkesin adına yazabilirdi.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Arkadaşlık (F2)
# ---------------------------------------------------------------------------
class FriendRequestCreate(BaseModel):
    """Arkadaşlık isteği gönder. Gönderen gövdede DEĞİL — token'dan."""
    to_user: UUID


class FriendRequestOut(BaseModel):
    request_id: UUID
    from_user: UUID
    to_user: UUID
    status: str
    created_at: datetime
    responded_at: datetime | None = None


class FriendOut(BaseModel):
    """Arkadaş listesi satırı.

    KAPSAM NOTU: kullanıcı adı ve fotoğrafı BURADA YOK — onlar user_db'de ve bu
    servis oraya bakamaz (database-per-service). Mobil, dönen id'leri
    `/user-api/internal/users/batch` ile tek istekte isme çevirir; favori listesinde
    uygulanan desenin aynısı."""
    user_id: UUID
    since: datetime


class FriendshipDurumOut(BaseModel):
    """İki kişi arasındaki ilişkinin tek kelimelik özeti — profil ekranındaki
    düğmenin ne yazacağını belirler ("Arkadaş ekle" / "İstek gönderildi" / …)."""
    durum: str = Field(description="yok | istek_gonderildi | istek_geldi | arkadas | kendisi")
    request_id: UUID | None = None


# ---------------------------------------------------------------------------
# Sohbet (F3)
# ---------------------------------------------------------------------------
class ConversationCreate(BaseModel):
    """Sohbet aç. İKİSİNDEN BİRİ verilir: arkadaşla dm ya da işletmeyle sohbet.

    İşletme sohbetini YALNIZCA kullanıcı açabilir (ürün kararı: işletme ilk mesajı
    atamaz, spam kapısı kapalı). Router bunu role ile zorlar."""
    other_user_id: UUID | None = None
    business_id: UUID | None = None


class ConversationOut(BaseModel):
    conversation_id: UUID
    kind: str
    # Karşı taraf: dm'de kullanıcı id'si, business sohbetinde işletme id'si.
    # İsim/fotoğraf BURADA YOK — user_db/business_db'de (database-per-service).
    other_id: UUID
    created_at: datetime
    last_message_at: datetime
    last_body: str | None = None
    last_kind: str | None = None
    last_sender_id: UUID | None = None
    last_created_at: datetime | None = None
    unread: int = 0
    # Karşı taraf bu sohbeti en son ne zaman okudu (hiç okumadıysa null) — çift tik için.
    other_last_read_at: datetime | None = None


class MessageCreate(BaseModel):
    """Mesaj gönder. kind='text' dışındaysa ref_id zorunlu (kart paylaşımı)."""
    body: str = Field(min_length=1, max_length=2000)
    kind: str = Field(default="text", pattern="^(text|business_card|menu_card)$")
    ref_id: UUID | None = None


class MessageOut(BaseModel):
    message_id: UUID
    conversation_id: UUID
    sender_id: UUID
    sender_role: str
    kind: str
    ref_id: UUID | None = None
    body: str
    created_at: datetime
    # true → gönderen hesabı silinmiş; istemci adı göstermez (KVKK kararı).
    sender_anonymized: bool = False


class ReadReceiptOut(BaseModel):
    conversation_id: UUID
    last_read_at: datetime


class BlockCreate(BaseModel):
    """İşletme bir kullanıcıyı engeller. Sebep opsiyonel, yalnız işletmenin kendi kaydı."""
    user_id: UUID
    reason: str | None = Field(default=None, max_length=300)


class BlockOut(BaseModel):
    user_id: UUID
    reason: str | None = None
    created_at: datetime


class MessageReportCreate(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


# ---------------------------------------------------------------------------
# Faz 12 — "Nerede yesek?" grup kararı
# ---------------------------------------------------------------------------
class KararCreate(BaseModel):
    """Karar kur. Sınırlar (üye 2–8, aday 2–6, süre) repo'da tek yerde denetlenir;
    burada yalnızca kaba boyut sınırı var (dev bir listeyle istek şişirilmesin)."""
    baslik: str = Field(default="Nerede yesek?", min_length=1, max_length=60)
    zaman: datetime | None = None
    sure_dk: int = Field(default=120, ge=30, le=1440)
    uye_idler: list[UUID] = Field(min_length=1, max_length=10)
    business_idler: list[UUID] = Field(min_length=1, max_length=10)


class KararAdayCreate(BaseModel):
    business_id: UUID


class KararOyUpdate(BaseModel):
    """Kişinin "olur" dediği adayların TAMAMI (çoklu onay). Boş liste = hiçbiri olmaz."""
    business_idler: list[UUID] = Field(default_factory=list, max_length=10)
