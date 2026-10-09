"""favorites tablosu (#5) — ham SQL (asyncpg).

Favori KULLANICININ verisidir → user_db'de durur. Hedefin (işletme/menü) DETAYI burada
YOKTUR; yalnızca (target_type, target_id) tutulur. Mobil, id listesini alıp ilgili
servisin toplu okuma ucuna (`/business-api/businesses/batch`, `/menu-api/menu/batch`)
tek istekle sorar — cross-DB join yok, N+1 yok.

Bu, #2'nin (yorum oyu → business_db) tam tersi gerekçedir; ikisi birlikte tek kuralı
anlatır: **veri, birlikte okunduğu yerde durur.**
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

GECERLI_TIPLER = ("business", "menu")


async def add(db: DB, user_id: UUID, target_type: str, target_id: UUID) -> bool:
    """Favoriye ekler. Zaten varsa False döner (hata DEĞİL) — uç yine 204 verir.

    İDEMPOTENT olması önemli: mobil kalbi iyimser günceller (justSubmitted deseni) ve
    çift dokunuş / yeniden deneme kaçınılmazdır. İkinci istek hata verirse arayüz
    yanlışlıkla geri alır."""
    row = await db.fetchrow(
        """
        INSERT INTO favorites (user_id, target_type, target_id)
        VALUES ($1, $2, $3)
        ON CONFLICT (user_id, target_type, target_id) DO NOTHING
        RETURNING created_at
        """,
        user_id, target_type, target_id,
    )
    return row is not None


async def remove(db: DB, user_id: UUID, target_type: str, target_id: UUID) -> None:
    """Favoriden çıkarır. Kayıt yoksa da sessizce başarılı (idempotent)."""
    await db.execute(
        "DELETE FROM favorites WHERE user_id = $1 AND target_type = $2 AND target_id = $3",
        user_id, target_type, target_id,
    )


async def list_for(
    db: DB, user_id: UUID, target_type: str | None, limit: int, offset: int,
) -> list[asyncpg.Record]:
    """Kullanıcının favorileri (en yeni önce). target_type verilmezse ikisi de döner."""
    return await db.fetch(
        """
        SELECT target_type, target_id, created_at
        FROM favorites
        WHERE user_id = $1 AND ($2::text IS NULL OR target_type = $2)
        ORDER BY created_at DESC
        LIMIT $3 OFFSET $4
        """,
        user_id, target_type, limit, offset,
    )


async def is_favorite(db: DB, user_id: UUID, target_type: str, target_id: UUID) -> bool:
    """Tek hedef favoride mi? (Detay sayfası açılırken kalbi dolu göstermek için —
    my-star deseninin aynısı: kullanıcıya özel durum ayrı uçtan sorulur.)"""
    return await db.fetchval(
        """
        SELECT true FROM favorites
        WHERE user_id = $1 AND target_type = $2 AND target_id = $3
        """,
        user_id, target_type, target_id,
    ) or False


async def delete_user_data(pool: asyncpg.Pool, user_id: UUID) -> None:
    """#18 — kimliğin user_db'deki izini siler (profil + favoriler). İDEMPOTENT.

    Burada anonimleştirme YOK: profil ve favori tamamen kişisel veridir, kimsenin
    istatistiğini beslemez. (Yorumlar başka veritabanlarında anonimleştiriliyor.)"""
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM favorites WHERE user_id = $1", user_id)
            # #6 — koleksiyonlar da kişisel veri (öğeleri CASCADE ile gider).
            # HERKESE AÇIK olanlar da siliniyor: içerik kullanıcının, hesabı silinince
            # başkasının görmeye devam etmesi KVKK'nın kapsadığı şeyin tam tersi olurdu.
            await conn.execute("DELETE FROM collections WHERE owner_id = $1", user_id)
            # Chef v2 kalıcı hafıza (Defter + sohbet geçmişi; mesajlar CASCADE).
            await conn.execute("DELETE FROM chef_sohbet WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM chef_defter WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM chef_hafiza WHERE user_id = $1", user_id)
            await conn.execute("DELETE FROM butce_modu WHERE user_id = $1", user_id)       # #33
            await conn.execute("DELETE FROM users WHERE user_id = $1", user_id)
