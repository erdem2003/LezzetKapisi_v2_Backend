"""
Arkadaşlık deposu — ham SQL (asyncpg). ORM yok.

İki kural bütün dosyayı biçimlendiriyor:

1. **Çift daima sıralıdır.** `friendships` satırı (LEAST, GREATEST) ile yazılır; bu
   sayede "A ile B arkadaş mı" sorusunun TEK cevabı ve tek satırı vardır.
2. **Çıkarma = sessiz filtre.** Kullanıcılar arası engelleme yok (ürün kararı).
   Arkadaşlıktan çıkaran kişi, çıkardığını `ignored_requesters`'a yazar: o kişi
   yeniden istek gönderebilir, istek veritabanına düşer ama "gelen istekler"
   listesinde GÖRÜNMEZ. Kimse engellendiğini öğrenmez, taciz de olmaz.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_REQ_COLS = "request_id, from_user, to_user, status, created_at, responded_at"


def _sirali(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    """(user_low, user_high) — karşılaştırma metin üzerinden, SQL'deki < ile aynı sıra."""
    return (a, b) if str(a) < str(b) else (b, a)


# ---------------------------------------------------------------------------
# Sorgular
# ---------------------------------------------------------------------------
async def arkadas_mi(db: DB, a: UUID, b: UUID) -> bool:
    low, high = _sirali(a, b)
    return await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM friendships WHERE user_low = $1 AND user_high = $2)",
        low, high,
    )


async def arkadas_listesi(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    """Arkadaşlar (en yeni önce). Çift tek satırda durduğu için iki yönü de okuruz."""
    return await db.fetch(
        """
        SELECT CASE WHEN user_low = $1 THEN user_high ELSE user_low END AS user_id,
               created_at AS since
        FROM friendships
        WHERE user_low = $1 OR user_high = $1
        ORDER BY created_at DESC
        """,
        user_id,
    )


async def arkadas_idleri(db: DB, user_id: UUID) -> list[UUID]:
    """Yalnızca id listesi — business servisi 'arkadaşlarının puanı' için bunu ister."""
    rows = await arkadas_listesi(db, user_id)
    return [r["user_id"] for r in rows]


async def gelen_istekler(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    """Bekleyen gelen istekler — SESSİZ FİLTRE burada uygulanır.

    Filtrelenen istek silinmez: karşı taraf gönderdiğini sanmaya devam eder
    ("engellendin" sinyali yok), alıcı ise hiç görmez."""
    return await db.fetch(
        f"""
        SELECT {_REQ_COLS} FROM friend_requests r
        WHERE r.to_user = $1 AND r.status = 'pending'
          AND NOT EXISTS (
              SELECT 1 FROM ignored_requesters i
              WHERE i.owner_id = $1 AND i.ignored_id = r.from_user
          )
        ORDER BY r.created_at DESC
        """,
        user_id,
    )


async def giden_istekler(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    return await db.fetch(
        f"SELECT {_REQ_COLS} FROM friend_requests "
        "WHERE from_user = $1 AND status = 'pending' ORDER BY created_at DESC",
        user_id,
    )


async def istek_getir(db: DB, request_id: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(
        f"SELECT {_REQ_COLS} FROM friend_requests WHERE request_id = $1", request_id
    )


async def bekleyen_istek(db: DB, from_user: UUID, to_user: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(
        f"SELECT {_REQ_COLS} FROM friend_requests "
        "WHERE from_user = $1 AND to_user = $2 AND status = 'pending'",
        from_user, to_user,
    )


async def durum(db: DB, ben: UUID, oteki: UUID) -> tuple[str, UUID | None]:
    """Profil ekranındaki düğmenin metnini belirleyen tek kelime."""
    if ben == oteki:
        return "kendisi", None
    if await arkadas_mi(db, ben, oteki):
        return "arkadas", None
    giden = await bekleyen_istek(db, ben, oteki)
    if giden is not None:
        return "istek_gonderildi", giden["request_id"]
    gelen = await bekleyen_istek(db, oteki, ben)
    if gelen is not None:
        # Sessizce süzülmüş bir istek "gelmemiş" sayılır: alıcı onu görmüyorsa
        # ekranda "isteğin var" yazmak da yanıltıcı olurdu.
        if await susturulmus_mu(db, ben, oteki):
            return "yok", None
        return "istek_geldi", gelen["request_id"]
    return "yok", None


async def susturulmus_mu(db: DB, owner_id: UUID, ignored_id: UUID) -> bool:
    return await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM ignored_requesters WHERE owner_id = $1 AND ignored_id = $2)",
        owner_id, ignored_id,
    )


# ---------------------------------------------------------------------------
# Yazmalar
# ---------------------------------------------------------------------------
async def istek_olustur(db: DB, from_user: UUID, to_user: UUID) -> asyncpg.Record | None:
    """Yeni istek. Zaten bekleyen bir istek varsa None (kısmi UNIQUE indeks)."""
    try:
        return await db.fetchrow(
            f"INSERT INTO friend_requests (from_user, to_user) VALUES ($1, $2) RETURNING {_REQ_COLS}",
            from_user, to_user,
        )
    except asyncpg.exceptions.UniqueViolationError:
        return None


async def istek_kabul(pool: asyncpg.Pool, request_id: UUID, to_user: UUID) -> asyncpg.Record | None:
    """İsteği kabul et ve arkadaşlığı kur — TEK transaction.

    Koşullu güncelleme (`AND status = 'pending'`): aynı istek iki kez kabul
    edilirse ikincisi satır döndürmez, no-op olur (idempotentlik).
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                UPDATE friend_requests
                   SET status = 'accepted', responded_at = now()
                 WHERE request_id = $1 AND to_user = $2 AND status = 'pending'
             RETURNING {_REQ_COLS}
                """,
                request_id, to_user,
            )
            if row is None:
                return None
            low, high = _sirali(row["from_user"], row["to_user"])
            await conn.execute(
                "INSERT INTO friendships (user_low, user_high) VALUES ($1, $2) "
                "ON CONFLICT DO NOTHING",
                low, high,
            )
            # Kabul eden taraf, karşı tarafı daha önce susturduysa artık anlamsız:
            # arkadaş olduk, isteklerini süzmeye devam etmek tutarsız olurdu.
            await conn.execute(
                "DELETE FROM ignored_requesters WHERE owner_id = $1 AND ignored_id = $2",
                to_user, row["from_user"],
            )
            return row


async def istek_reddet(db: DB, request_id: UUID, to_user: UUID) -> bool:
    """Reddet. Kayıt SİLİNMEZ: aynı kişi tekrar istek gönderebilsin diye statü değişir."""
    row = await db.fetchrow(
        "UPDATE friend_requests SET status = 'rejected', responded_at = now() "
        "WHERE request_id = $1 AND to_user = $2 AND status = 'pending' RETURNING request_id",
        request_id, to_user,
    )
    return row is not None


async def istek_iptal(db: DB, request_id: UUID, from_user: UUID) -> bool:
    """Gönderen kendi isteğini geri çeker."""
    row = await db.fetchrow(
        "UPDATE friend_requests SET status = 'cancelled', responded_at = now() "
        "WHERE request_id = $1 AND from_user = $2 AND status = 'pending' RETURNING request_id",
        request_id, from_user,
    )
    return row is not None


async def arkadasliktan_cikar(pool: asyncpg.Pool, ben: UUID, oteki: UUID) -> bool:
    """Arkadaşlıktan çıkar + karşı tarafı sessiz filtreye al — tek transaction.

    İki iş birlikte olmalı: yalnız çıkarılsa, çıkarılan kişi saniyeler içinde yeni
    istek gönderip aynı yere dönebilirdi (bu, 'engelleme yerine çıkarma' kararının
    tek açık kapısıydı).
    """
    low, high = _sirali(ben, oteki)
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "DELETE FROM friendships WHERE user_low = $1 AND user_high = $2 RETURNING user_low",
                low, high,
            )
            if row is None:
                return False
            await conn.execute(
                "INSERT INTO ignored_requesters (owner_id, ignored_id) VALUES ($1, $2) "
                "ON CONFLICT DO NOTHING",
                ben, oteki,
            )
            return True


async def sessiz_filtreyi_kaldir(db: DB, owner_id: UUID, ignored_id: UUID) -> bool:
    """Kullanıcı fikrini değiştirirse: o kişinin istekleri yeniden görünür olur."""
    row = await db.fetchrow(
        "DELETE FROM ignored_requesters WHERE owner_id = $1 AND ignored_id = $2 RETURNING owner_id",
        owner_id, ignored_id,
    )
    return row is not None


async def kullaniciyi_temizle(pool: asyncpg.Pool, user_id: UUID) -> int:
    """KVKK — hesap silindi: arkadaşlıkları ve istekleri kaldır (F5'te çağrılır).

    Mesajlara DOKUNMAZ: mesaj metni karşı tarafta kalır, yalnız kimlik anonimleşir
    (ürün kararı). Dönen sayı silinen arkadaşlık satırı sayısıdır."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            sonuc = await conn.execute(
                "DELETE FROM friendships WHERE user_low = $1 OR user_high = $1", user_id
            )
            await conn.execute(
                "DELETE FROM friend_requests WHERE from_user = $1 OR to_user = $1", user_id
            )
            await conn.execute(
                "DELETE FROM ignored_requesters WHERE owner_id = $1 OR ignored_id = $1", user_id
            )
            return int(sonuc.split()[-1])
