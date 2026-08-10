"""users tablosu — ham SQL (asyncpg).

username_lower, username'den TÜRETİLİR (aramada + benzersizlikte büyük/küçük harf farkını
yok eder). user_id ÜRETİLMEZ: çağıran JWT sub'ı (= credentials.id) verir.

İki benzersizlik kısıtı vardır:
  - user_id (PK)              → aynı kullanıcı ikinci profil açamaz (create'te ON CONFLICT → None → 409).
  - username_lower (UNIQUE)   → aynı kullanıcı adı iki kişide olamaz (INSERT/UPDATE'te
                                asyncpg.UniqueViolationError → router 409'a çevirir).
"""

from uuid import UUID

import asyncpg

# Pool da Connection da fetch/execute'e sahip; ikisini de kabul ederiz.
DB = asyncpg.Pool | asyncpg.Connection

# UserOut için ortak kolon listesi (username_lower HARİÇ — iç alan).
_COLS = """
    user_id, username, gender, profile_photo, created_at, updated_at
"""


async def create_user(
    db: DB,
    user_id: UUID,
    *,
    username: str,
    gender: str | None,
    profile_photo: str | None,
) -> asyncpg.Record | None:
    """Profil satırını oluşturur. user_id (=sub) PK olduğu için zaten varsa
    ON CONFLICT DO NOTHING → None döner (çağıran 409 verir).
    username_lower başka kullanıcıda ise UniqueViolationError fırlar (router yakalar)."""
    return await db.fetchrow(
        f"""
        INSERT INTO users (user_id, username, username_lower, gender, profile_photo)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (user_id) DO NOTHING
        RETURNING {_COLS}
        """,
        user_id, username, username.lower(), gender, profile_photo,
    )


async def get_user_by_id(db: DB, user_id: UUID) -> asyncpg.Record | None:
    """Tek kullanıcı profilini getirir (/me, sahiplik ve herkese açık görüntüleme için). Yoksa None."""
    return await db.fetchrow(
        f"SELECT {_COLS} FROM users WHERE user_id = $1",
        user_id,
    )


async def update_user(
    db: DB,
    user_id: UUID,
    *,
    username: str,
    gender: str | None,
    profile_photo: str | None,
) -> asyncpg.Record | None:
    """Değiştirilebilir alanların TAMAMINI yazar (çağıran, mevcutla birleştirip verir →
    kısmi PATCH etkisi). username_lower yeniden türetilir; updated_at yenilenir."""
    return await db.fetchrow(
        f"""
        UPDATE users SET
            username       = $2,
            username_lower = $3,
            gender         = $4,
            profile_photo  = $5,
            updated_at     = now()
        WHERE user_id = $1
        RETURNING {_COLS}
        """,
        user_id, username, username.lower(), gender, profile_photo,
    )
