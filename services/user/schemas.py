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


class UserUpdate(BaseModel):
    """Kısmi güncelleme — PATCH. Tüm alanlar opsiyonel; yalnızca gönderilenler değişir."""
    username: str | None = Field(default=None, min_length=2, max_length=40)
    gender: str | None = Field(default=None, max_length=20)
    profile_photo: str | None = Field(default=None, max_length=500)


# ---- Yanıtlar --------------------------------------------------------------

class UserOut(BaseModel):
    """Kullanıcı profili yanıtı. username_lower iç alandır, dışarı verilmez."""
    user_id: UUID
    username: str
    gender: str | None
    profile_photo: str | None
    created_at: datetime
    updated_at: datetime
