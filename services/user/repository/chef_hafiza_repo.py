"""
Chef v2 kalıcı hafıza — Defter + sohbet geçmişi (migrations/20261009150000_chef_hafiza.sql).

Kural: rıza (chef_hafiza.acik) yoksa YAZMA fonksiyonları no-op'tur ve False döner. Bu kontrol
burada (tek yerde) yapılır ki hiçbir çağıran unutamasın.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_DEFTER_COLS = "bilgi_id, tur, metin, kaynak, created_at"
_SOHBET_COLS = "sohbet_id, baslik, ozet, created_at, son_mesaj_at"
BASLIK_UZUNLUK = 60


async def hafiza_durumu(db: DB, user_id: UUID) -> "bool | None":
    """None = rıza hiç sorulmadı (mobil ilk tanışmada sorar); True/False = verdiği cevap."""
    return await db.fetchval("SELECT acik FROM chef_hafiza WHERE user_id = $1", user_id)


async def hafiza_acik_mi(db: DB, user_id: UUID) -> bool:
    return bool(await db.fetchval("SELECT acik FROM chef_hafiza WHERE user_id = $1", user_id))


async def hafiza_ayarla(db: DB, user_id: UUID, acik: bool) -> bool:
    """Rıza ver/geri çek. Geri çekmek veriyi SİLMEZ (silme ayrı ve açık bir işlem: tumunu_sil)."""
    return await db.fetchval(
        """
        INSERT INTO chef_hafiza (user_id, acik, riza_at) VALUES ($1, $2, CASE WHEN $2 THEN now() END)
        ON CONFLICT (user_id) DO UPDATE SET acik = EXCLUDED.acik, updated_at = now(),
            riza_at = CASE WHEN EXCLUDED.acik THEN now() ELSE chef_hafiza.riza_at END
        RETURNING acik
        """,
        user_id, acik,
    )


async def defter(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    return await db.fetch(
        f"SELECT {_DEFTER_COLS} FROM chef_defter WHERE user_id = $1 ORDER BY tur, created_at DESC", user_id,
    )


async def bilgi_ekle(db: DB, user_id: UUID, tur: str, metin: str, kaynak: str) -> "asyncpg.Record | None":
    """İdempotent ekleme (aynı metin varsa mevcut kayıt döner). Rıza yoksa None.
    Kullanıcının elle girdiği bilgi rıza istemez: Defter'e kendisi yazıyor."""
    if kaynak == "tadim" and not await hafiza_acik_mi(db, user_id):
        return None
    return await db.fetchrow(
        f"""
        INSERT INTO chef_defter (user_id, tur, metin, kaynak) VALUES ($1, $2, $3, $4)
        ON CONFLICT (user_id, lower(metin)) DO UPDATE SET metin = chef_defter.metin
        RETURNING {_DEFTER_COLS}
        """,
        user_id, tur, metin.strip(), kaynak,
    )


async def bilgi_sil(db: DB, user_id: UUID, bilgi_id: UUID) -> bool:
    return await db.fetchval(
        "DELETE FROM chef_defter WHERE user_id = $1 AND bilgi_id = $2 RETURNING true", user_id, bilgi_id,
    ) or False


async def tur_kaydet(db: asyncpg.Pool, user_id: UUID, sohbet_id: str, soru: str,
                     cevap: str, kartlar: "str | None") -> bool:
    """Bir soru-cevap turunu kalıcı geçmişe yazar. Rıza yoksa hiçbir şey yazmaz (False).
    Başka kullanıcının sohbet_id'sine yazılamaz: sohbet varsa sahibi eşleşmeli."""
    async with db.acquire() as conn:
        async with conn.transaction():
            if not await hafiza_acik_mi(conn, user_id):
                return False
            sahip = await conn.fetchval(
                """
                INSERT INTO chef_sohbet (sohbet_id, user_id, baslik) VALUES ($1, $2, $3)
                ON CONFLICT (sohbet_id) DO UPDATE SET son_mesaj_at = now()
                RETURNING user_id
                """,
                sohbet_id, user_id, soru.strip()[:BASLIK_UZUNLUK],
            )
            if sahip != user_id:
                return False
            await conn.executemany(
                "INSERT INTO chef_mesaj (sohbet_id, rol, metin, kartlar) VALUES ($1, $2, $3, $4)",
                [(sohbet_id, "kullanici", soru, None), (sohbet_id, "asistan", cevap, kartlar)],
            )
    return True


async def sohbetler(db: DB, user_id: UUID, q: "str | None", limit: int) -> list[asyncpg.Record]:
    """Sohbet geçmişi (Figma 37): başlıkta ya da mesajlarda arama, en yeni önce."""
    return await db.fetch(
        f"""
        SELECT {_SOHBET_COLS},
               (SELECT count(*) FROM chef_mesaj m WHERE m.sohbet_id = s.sohbet_id) AS mesaj_sayisi
          FROM chef_sohbet s
         WHERE s.user_id = $1
           AND ($2::text IS NULL OR s.baslik ILIKE '%' || $2 || '%'
                OR EXISTS (SELECT 1 FROM chef_mesaj m WHERE m.sohbet_id = s.sohbet_id
                           AND m.metin ILIKE '%' || $2 || '%'))
         ORDER BY s.son_mesaj_at DESC
         LIMIT $3
        """,
        user_id, q, limit,
    )


async def sohbet_mesajlari(db: DB, user_id: UUID, sohbet_id: str, limit: int = 200) -> "list[asyncpg.Record] | None":
    """Sohbetin mesajları (eski sohbete dönüş, Figma 38). Başkasının sohbetiyse None."""
    if await db.fetchval("SELECT user_id FROM chef_sohbet WHERE sohbet_id = $1", sohbet_id) != user_id:
        return None
    return await db.fetch(
        """SELECT rol, metin, kartlar, created_at FROM (
               SELECT * FROM chef_mesaj WHERE sohbet_id = $1 ORDER BY mesaj_id DESC LIMIT $2
           ) t ORDER BY mesaj_id""",
        sohbet_id, limit,
    )


async def sohbet_sil(db: DB, user_id: UUID, sohbet_id: str) -> bool:
    return await db.fetchval(
        "DELETE FROM chef_sohbet WHERE user_id = $1 AND sohbet_id = $2 RETURNING true", user_id, sohbet_id,
    ) or False


async def tumunu_sil(db: asyncpg.Pool, user_id: UUID) -> None:
    """Figma 39 "Tüm hafızayı sil" ve KVKK hesap silme: Defter + sohbetler + rıza kaydı."""
    async with db.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM chef_sohbet WHERE user_id = $1", user_id)   # mesajlar CASCADE
            await conn.execute("DELETE FROM chef_defter WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM chef_hafiza WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM butce_modu WHERE user_id = $1", user_id)


# ---------------------------------------------------------------------------
# #33 Bütçe modu (migrations/20261009160000_butce_modu.sql) — satır yoksa kapalı, 150 TL
# ---------------------------------------------------------------------------
async def butce(db: DB, user_id: UUID) -> dict:
    row = await db.fetchrow("SELECT acik, ust_fiyat FROM butce_modu WHERE user_id = $1", user_id)
    return dict(row) if row else {"acik": False, "ust_fiyat": 150}


async def butce_ayarla(db: DB, user_id: UUID, acik: bool, ust_fiyat: int) -> dict:
    row = await db.fetchrow(
        """INSERT INTO butce_modu (user_id, acik, ust_fiyat) VALUES ($1, $2, $3)
           ON CONFLICT (user_id) DO UPDATE SET acik = EXCLUDED.acik, ust_fiyat = EXCLUDED.ust_fiyat,
               updated_at = now()
           RETURNING acik, ust_fiyat""",
        user_id, acik, ust_fiyat,
    )
    return dict(row)
