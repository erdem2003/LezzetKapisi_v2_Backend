"""
Koleksiyon (#6) — paylaşılabilir liste. Ham SQL.

FAVORİDEN (#5) FARKI ve varlık sebebi: **başkasına gösterilebilir olması**.
Favori özeldir; koleksiyon paylaşılır — organik yayılmanın tek ucuz yolu.
İkinci fark: koleksiyon SIRALI (`position`), yani "en iyiden en kötüye" bir anlam taşır.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_COLS = "collection_id, owner_id, title, description, is_public, created_at, updated_at"


async def create(db: DB, owner_id: UUID, title: str, description: str | None,
                 is_public: bool) -> asyncpg.Record:
    return await db.fetchrow(
        f"""INSERT INTO collections (owner_id, title, description, is_public)
            VALUES ($1, $2, $3, $4) RETURNING {_COLS}""",
        owner_id, title, description, is_public,
    )


async def get(db: DB, collection_id: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(
        f"SELECT {_COLS} FROM collections WHERE collection_id = $1", collection_id,
    )


async def list_own(db: DB, owner_id: UUID) -> list[asyncpg.Record]:
    return await db.fetch(
        f"""SELECT {_COLS}, (SELECT count(*) FROM collection_items i
                              WHERE i.collection_id = c.collection_id) AS item_count
              FROM collections c WHERE owner_id = $1 ORDER BY updated_at DESC""",
        owner_id,
    )


async def list_public(db: DB, limit: int, offset: int) -> list[asyncpg.Record]:
    """Keşfet: herkese açık koleksiyonlar. Kısmi indeks (WHERE is_public) kullanır."""
    return await db.fetch(
        f"""SELECT {_COLS}, (SELECT count(*) FROM collection_items i
                              WHERE i.collection_id = c.collection_id) AS item_count
              FROM collections c WHERE is_public
             ORDER BY updated_at DESC LIMIT $1 OFFSET $2""",
        limit, offset,
    )


async def update(db: DB, collection_id: UUID, owner_id: UUID, title: str | None,
                 description: str | None, is_public: bool | None) -> asyncpg.Record | None:
    """Sahiplik SQL'de. COALESCE ile kısmi güncelleme: verilmeyen alan değişmez."""
    return await db.fetchrow(
        f"""UPDATE collections
               SET title       = COALESCE($3, title),
                   description = COALESCE($4, description),
                   is_public   = COALESCE($5, is_public),
                   updated_at  = now()
             WHERE collection_id = $1 AND owner_id = $2
            RETURNING {_COLS}""",
        collection_id, owner_id, title, description, is_public,
    )


async def delete(db: DB, collection_id: UUID, owner_id: UUID) -> bool:
    sonuc = await db.execute(
        "DELETE FROM collections WHERE collection_id = $1 AND owner_id = $2",
        collection_id, owner_id,
    )
    return sonuc.endswith("1")


async def add_item(db: DB, collection_id: UUID, owner_id: UUID, target_type: str,
                   target_id: UUID, note: str | None) -> bool:
    """Öğe ekler — İDEMPOTENT (aynı öge iki kez eklenirse notu güncellenir).

    ⚠️ SAHİPLİK ALT SORGUDA: `INSERT ... SELECT ... WHERE EXISTS(sahibi mi)`.
    Önce okuyup sonra yazmak yerine tek sorguda; arada koleksiyon silinirse ya da
    sahibi değişirse yarış durumu oluşmasın.

    position: sona eklenir (mevcut en büyük + 1). Kullanıcı sonradan sıralayabilir."""
    sonuc = await db.execute(
        """
        INSERT INTO collection_items (collection_id, target_type, target_id, note, position)
        SELECT $1, $3, $4, $5,
               COALESCE((SELECT max(position) + 1 FROM collection_items
                          WHERE collection_id = $1), 0)
         WHERE EXISTS (SELECT 1 FROM collections
                        WHERE collection_id = $1 AND owner_id = $2)
        ON CONFLICT (collection_id, target_type, target_id)
        DO UPDATE SET note = EXCLUDED.note
        """,
        collection_id, owner_id, target_type, target_id, note,
    )
    return not sonuc.endswith("0")


async def remove_item(db: DB, collection_id: UUID, owner_id: UUID,
                      target_type: str, target_id: UUID) -> bool:
    sonuc = await db.execute(
        """DELETE FROM collection_items i
            USING collections c
            WHERE i.collection_id = c.collection_id
              AND i.collection_id = $1 AND c.owner_id = $2
              AND i.target_type = $3 AND i.target_id = $4""",
        collection_id, owner_id, target_type, target_id,
    )
    return sonuc.endswith("1")


async def items(db: DB, collection_id: UUID) -> list[asyncpg.Record]:
    """Koleksiyonun öğeleri, SIRAYLA.

    Yalnızca (target_type, target_id) döner — işletme/menü DETAYI başka DB'lerde ve
    mobil onları kendi uçlarından toplu çeker (`/business-api/batch`). Cross-DB join
    yok; bu, projedeki `favorites` deseninin aynısı."""
    return await db.fetch(
        """SELECT target_type, target_id, note, position, added_at
             FROM collection_items WHERE collection_id = $1
            ORDER BY position, added_at""",
        collection_id,
    )


async def reorder(db: DB, collection_id: UUID, owner_id: UUID,
                  sira: list[tuple[str, UUID, int]]) -> bool:
    """Öğeleri yeniden sıralar (tek transaction).

    Sıralama koleksiyonun anlamının parçası ("en iyiden en kötüye"); tek tek
    güncellemek yarım kalmış bir sıralama bırakabilirdi."""
    if not sira:
        return False
    async with db.acquire() as conn:
        async with conn.transaction():
            sahibi = await conn.fetchval(
                "SELECT 1 FROM collections WHERE collection_id = $1 AND owner_id = $2",
                collection_id, owner_id,
            )
            if not sahibi:
                return False
            for tip, hedef, poz in sira:
                await conn.execute(
                    """UPDATE collection_items SET position = $4
                        WHERE collection_id = $1 AND target_type = $2 AND target_id = $3""",
                    collection_id, tip, hedef, poz,
                )
            await conn.execute(
                "UPDATE collections SET updated_at = now() WHERE collection_id = $1",
                collection_id,
            )
    return True


async def delete_user_collections(db: DB, owner_id: UUID) -> int:
    """KVKK — hesap silinince koleksiyonlar da gider (öğeler CASCADE)."""
    sonuc = await db.execute("DELETE FROM collections WHERE owner_id = $1", owner_id)
    return int(sonuc.split()[-1]) if sonuc else 0
