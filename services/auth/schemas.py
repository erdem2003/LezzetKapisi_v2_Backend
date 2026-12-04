"""
Auth istek/yanıt modelleri (pydantic).

FastAPI bu modellerle gelen JSON'u otomatik doğrular: geçersiz e-posta, kısa
şifre, yanlış rol veya 6 haneli olmayan kod gelirse endpoint'e girmeden 422 döner.
"""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field
from uuid import UUID


# ---- İstekler --------------------------------------------------------------

class YasalOnay(BaseModel):
    """Kayıtta onaylanan yasal metin ve SÜRÜMÜ (mobilde metnin 'Son güncelleme' tarihi)."""
    belge: Literal["kvkk", "kullanim"]
    surum: str = Field(min_length=1, max_length=32)


class RegisterRequest(BaseModel):
    email: EmailStr                                      # geçerli e-posta formatı zorunlu
    password: str = Field(min_length=6, max_length=128)  # en az 6 karakter
    role: Literal["user", "business"] = "user"           # sadece bu iki rol; varsayılan user
    # Test raporu 2026-11-24 #4 — onay sunucuda kayıt altına alınır (yasal_onaylar).
    # Varsayılan boş liste: alanı göndermeyen eski APK'lar kırılmasın; yeni APK her zaman gönderir.
    onaylar: list[YasalOnay] = Field(default_factory=list, max_length=4)


class VerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")                # tam 6 rakam
    # GÜVENLİK (2026-09-25): doğrulama ŞİFREYİ DE ister. Neden: doğrulanmamış bir hesaba
    # yeniden kayıt şifreyi ezebiliyor (squatting'e karşı bilinçli). Şifre sorulmasaydı
    # saldırgan kurbanın doğrulanmamış hesabına kendi şifresiyle yeniden kayıt olur, kurban
    # e-postasına gelen kodu girer ve hesabı saldırganın şifresiyle doğrulamış olurdu.
    # Şifre istenince kodu elinde tutan kişi, doğrulanan hesabın şifresini de bilmek zorunda.
    password: str = Field(min_length=1, max_length=128)


class ResendRequest(BaseModel):
    email: EmailStr


class BroadcastRequest(BaseModel):
    """#53 — admin bildirim yayını isteği."""
    hedef: Literal["all", "user", "business"]
    baslik: str = Field(min_length=1, max_length=80)
    metin: str = Field(min_length=1, max_length=240)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


# ---- Yanıtlar --------------------------------------------------------------

class MessageResponse(BaseModel):
    message: str


class BroadcastResponse(BaseModel):
    """#53 — kaç hesaba event bırakıldığı (gerçekten teslim edildiği değil —
    teslim push_worker'ın işi, burada yalnız fan-out sayısı görünür)."""
    alici_sayisi: int


class TokenResponse(BaseModel):
    """login VE refresh yanıtı: hem access hem refresh token.

    C4'ten sonra refresh de bu modeli döner (eskiden yalnızca access dönüyordu):
    her yenilemede refresh token de değişiyor (rotasyon). Çağıran taraf yanıttaki
    refresh_token'ı SAKLAMALI; saklamazsa bir sonraki yenilemede elindeki token
    iptal edilmiş olacağı için 401 alır.
    """
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    # Faz 10: çalışan geçici şifreyle girdiyse true → uygulama önce şifre değiştirme ekranı açar.
    sifre_degismeli: bool = False


class InternalCredentialResponse(BaseModel):
    """Servisler-arası (internal) kimlik bilgisi — Mail Worker sub_id→email için kullanır.
    DIŞARIYA açılan bir uç değildir (bkz. routers/internal.py)."""
    id: str
    email: EmailStr
    role: str


class DeleteAccountRequest(BaseModel):
    """#18 — hesap silme. Access token'a EK OLARAK şifre istenir: geri dönüşü olmayan
    işlem, ele geçirilmiş bir oturumla yapılamamalı."""
    password: str = Field(min_length=1, max_length=200)


# --- #13: push bildirimi icin cihaz jetonu -----------------------------------


class DeviceTokenRequest(BaseModel):
    """Mobil, FCM jetonunu her açılışta gönderir (jeton kendiliğinden yenilenebilir).

    Kimlik gövdede DEĞİL — JWT'den (`sub`) okunur. Aksi hâlde bir kullanıcı
    başkasının hesabına cihaz kaydedip onun bildirimlerini kendi telefonuna
    yönlendirebilirdi."""

    token: str = Field(min_length=10, max_length=512)
    platform: str = Field(default="android", pattern="^(android|ios|web)$")


class DeviceTokensOut(BaseModel):
    """İÇ UÇ — Push Worker'ın gördüğü liste."""

    subject_id: UUID
    tokens: list[str]


class SifreDegistirRequest(BaseModel):
    """Faz 10 — oturumdaki hesabın şifresini değiştirir (çalışanın ilk girişi dahil)."""
    eski_sifre: str = Field(..., min_length=1, max_length=128)
    yeni_sifre: str = Field(..., min_length=6, max_length=128)


class CalisanOlusturRequest(BaseModel):
    """İç uç: business servisi çağırır."""
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    isletme_id: UUID


class CalisanSifreRequest(BaseModel):
    password: str = Field(..., min_length=6, max_length=128)

class SifreSifirlaIsteRequest(BaseModel):
    """Şifremi unuttum 1. adım — kod bu adrese gönderilir (hesap varsa)."""
    email: EmailStr


class SifreSifirlaOnaylaRequest(BaseModel):
    """Şifremi unuttum 2. adım — e-postadaki kod + yeni şifre."""
    email: EmailStr
    kod: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    yeni_sifre: str = Field(min_length=6, max_length=128)


class GoogleGirisRequest(BaseModel):
    """Google ile giriş — cihazdaki Credential Manager'ın verdiği Google kimlik jetonu.
    onaylar: ilk girişte hesap açılırken KVKK/kullanım onayının izi (kayıttaki gibi)."""
    id_token: str = Field(min_length=20, max_length=4096)
    onaylar: list[YasalOnay] = Field(default_factory=list, max_length=4)
