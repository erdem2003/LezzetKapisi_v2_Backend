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
    user_id, username, gender, profile_photo, city, created_at, updated_at
"""


async def create_user(
    db: DB,
    user_id: UUID,
    *,
    username: str,
    gender: str | None,
    profile_photo: str | None,
    city: str | None = None,
) -> asyncpg.Record | None:
    """Profil satırını oluşturur. user_id (=sub) PK olduğu için zaten varsa
    ON CONFLICT DO NOTHING → None döner (çağıran 409 verir).
    username_lower başka kullanıcıda ise UniqueViolationError fırlar (router yakalar)."""
    return await db.fetchrow(
        f"""
        INSERT INTO users (user_id, username, username_lower, gender, profile_photo, city)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (user_id) DO NOTHING
        RETURNING {_COLS}
        """,
        user_id, username, username.lower(), gender, profile_photo, city,
    )


async def get_user_by_id(db: DB, user_id: UUID) -> asyncpg.Record | None:
    """Tek kullanıcı profilini getirir (/me, sahiplik ve herkese açık görüntüleme için). Yoksa None."""
    return await db.fetchrow(
        f"SELECT {_COLS} FROM users WHERE user_id = $1",
        user_id,
    )


async def get_users_by_ids(db: DB, user_ids: list[UUID]) -> list[asyncpg.Record]:
    """Birden cok kullanicinin GORUNUR profili (username + foto) — tek sorguda.

    #51 icin eklendi: cekilis dogrulama ekrani kazananlari ham UUID olarak
    listeliyordu, kimse kimi tanimiyordu. Kullanici verisi user_db'de, cekilis
    business_db'de → cross-DB JOIN yok, business servisi bunu internal HTTP ile
    sorar (`/menu/{id}/ozet` deseninin ayni yonu).

    `= ANY($1)` ile TEK sorgu: id basina ayri istek N+1 olurdu.
    E-posta DONMEZ — o auth_db'de ve burada isi yok."""
    if not user_ids:
        return []
    return await db.fetch(
        "SELECT user_id, username, profile_photo FROM users WHERE user_id = ANY($1::uuid[])",
        user_ids,
    )


async def search_users(db: DB, q: str, haric: UUID, limit: int = 20) -> list[asyncpg.Record]:
    """Kullanici adiyla arama (Faz 8 — arkadas ekleme ekrani).

    `username_lower` uzerinde ONEK aramasi (`q%`): benzersizlik indeksi zaten bu
    kolonda, onek sorgusu o indeksi KULLANIR. Icerik aramasi (`%q%`) indeksi
    kullanamaz ve her aramada tam tarama yapardi.

    `haric` = arayan kisi: kendini arama sonucunda gormek anlamsiz (kendine
    arkadaslik istegi gonderilemiyor zaten, CHECK ile de kapali).

    LIKE ozel karakterleri (% _) kacislanir: "a%" yazan kullanici butun listeyi
    almasin."""
    desen = q.lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    return await db.fetch(
        "SELECT user_id, username, profile_photo FROM users "
        "WHERE username_lower LIKE $1 AND user_id <> $2 "
        "ORDER BY username_lower LIMIT $3",
        desen, haric, limit,
    )


async def update_user(
    db: DB,
    user_id: UUID,
    *,
    username: str,
    gender: str | None,
    profile_photo: str | None,
    city: str | None,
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
            city           = $6,
            updated_at     = now()
        WHERE user_id = $1
        RETURNING {_COLS}
        """,
        user_id, username, username.lower(), gender, profile_photo, city,
    )
