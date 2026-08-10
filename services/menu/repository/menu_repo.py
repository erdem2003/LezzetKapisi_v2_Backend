"""menu_items + food_categories — ham SQL (asyncpg).

menu_items SABİT veriyi tutar; oynak sayaçlar menu_stats'ta. Öğe oluşturulunca
menu_stats'ta da (varsayılan sıfırlarla) bir satır açılır (1:1) — tek transaction.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

# MenuItemOut için ortak kolon listesi (SABİT alanlar).
_COLS = """
    menu_id, business_id, food_name, food_description, food_price,
    food_photo_url, category_ids, active, created_at, updated_at
"""


async def create_menu_item(
    pool: asyncpg.Pool,
    business_id: UUID,
    *,
    food_name: str,
    food_description: str | None,
    food_price: float,
    food_photo_url: str | None,
    category_ids: list[int],
) -> asyncpg.Record:
    """menu_items satırını oluşturur + menu_stats'ta 1:1 boş satır açar (tek transaction)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO menu_items
                    (business_id, food_name, food_description, food_price, food_photo_url, category_ids)
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING {_COLS}
                """,
                business_id, food_name, food_description, food_price, food_photo_url, category_ids,
            )
            await conn.execute("INSERT INTO menu_stats (menu_id) VALUES ($1)", row["menu_id"])
    return row


async def get_menu_item(db: DB, menu_id: UUID) -> asyncpg.Record | None:
    """Tek menü öğesini getirir (sahiplik kontrolü + detay için). Yoksa None."""
    return await db.fetchrow(f"SELECT {_COLS} FROM menu_items WHERE menu_id = $1", menu_id)


async def list_by_business(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    """Bir işletmenin AKTİF menü öğeleri (en yeni önce). Cache'lenen sorgu."""
    return await db.fetch(
        f"SELECT {_COLS} FROM menu_items WHERE business_id = $1 AND active ORDER BY created_at DESC",
        business_id,
    )


# --- Curated (ana sayfa menü rafları) ----------------------------------------
# Menü öğesi SABİT kolonları (m. önekli, _COLS ile aynı) döner; oynak menu_stats router'da
# _attach_stats ile TAZE bindirilir. business_ids: None → tüm iller ('Tümü'); [id..] → o ildeki
# işletmelerin menüleri (business servisinin aggregator'ından gelir). MIN_RATED: az veride 1.
_CURATED_COLS = (
    "m.menu_id, m.business_id, m.food_name, m.food_description, m.food_price, "
    "m.food_photo_url, m.category_ids, m.active, m.created_at, m.updated_at"
)
MIN_RATED = 1


async def curated(
    db: DB, kind: str, business_ids: "list[UUID] | None", limit: int,
) -> list[asyncpg.Record]:
    """Ana sayfa menü rafı. kind:
       - best_pp    → en iyi fiyat/performans (average_price_performance, en az MIN_RATED oy).
       - top_rated  → en beğenilen menüler (average_star, en az MIN_RATED oy).
    business_ids None → il filtresi yok; [] (boş) → boş liste (o ilde işletme yok);
    [id..] → yalnızca o işletmelerin menüleri. Bilinmeyen kind → boş liste."""
    if business_ids is not None and len(business_ids) == 0:
        return []                                  # şehir seçili ama o ilde işletme yok
    if kind == "best_pp":
        having, order = "s.count_price_performance", "s.average_price_performance DESC, s.count_price_performance DESC"
    elif kind == "top_rated":
        having, order = "s.count_star", "s.average_star DESC, s.count_star DESC"
    else:
        return []
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS}
        FROM menu_items m JOIN menu_stats s USING (menu_id)
        WHERE m.active AND {having} >= {MIN_RATED}
          AND ($2::uuid[] IS NULL OR m.business_id = ANY($2::uuid[]))
        ORDER BY {order}
        LIMIT $1
        """,
        limit, business_ids,
    )


async def update_menu_item(
    db: DB,
    menu_id: UUID,
    *,
    food_name: str,
    food_description: str | None,
    food_price: float,
    food_photo_url: str | None,
    category_ids: list[int],
    active: bool,
) -> asyncpg.Record | None:
    """SABİT alanların tamamını yazar (çağıran mevcutla birleştirir → kısmi PATCH etkisi).
    updated_at yenilenir (cache invalidasyonunun tetikleyicisi)."""
    return await db.fetchrow(
        f"""
        UPDATE menu_items SET
            food_name        = $2,
            food_description = $3,
            food_price       = $4,
            food_photo_url   = $5,
            category_ids     = $6,
            active           = $7,
            updated_at       = now()
        WHERE menu_id = $1
        RETURNING {_COLS}
        """,
        menu_id, food_name, food_description, food_price, food_photo_url, category_ids, active,
    )


async def soft_delete(db: DB, menu_id: UUID) -> None:
    """Menüden kaldır = active=false (geçmiş/istatistik korunur). Sert silme yok."""
    await db.execute("UPDATE menu_items SET active = false, updated_at = now() WHERE menu_id = $1", menu_id)


async def list_food_categories(db: DB) -> list[asyncpg.Record]:
    """22 yemek kategorisi (food_id + ad). Statik → cache'lenir."""
    return await db.fetch("SELECT food_id, food_name FROM food_categories ORDER BY food_id")


async def upsert_star(db: DB, menu_id: UUID, sender_id: UUID, star_value: float) -> None:
    """Kullanıcının bir yemeğe yıldızı — UNIQUE(sender_id, menu_id) → tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron)."""
    await db.execute(
        """
        INSERT INTO menu_stars (sender_id, menu_id, star_value)
        VALUES ($1, $2, $3)
        ON CONFLICT (sender_id, menu_id)
        DO UPDATE SET star_value = EXCLUDED.star_value, updated_at = now()
        """,
        sender_id, menu_id, star_value,
    )


async def get_user_star(db: DB, menu_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU yemeğe verdiği yıldız (varsa). Yoksa None (henüz oy vermemiş).
    Mobil, menü sayfasını açınca 'önceki oyunu dolu göstermek' için çağırır."""
    row = await db.fetchrow(
        "SELECT star_value FROM menu_stars WHERE menu_id = $1 AND sender_id = $2",
        menu_id, sender_id,
    )
    return row["star_value"] if row is not None else None


async def upsert_price_performance(db: DB, menu_id: UUID, sender_id: UUID, value: float) -> None:
    """Kullanıcının bir yemeğe fiyat/performansı — UNIQUE(sender_id, menu_id) → tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron)."""
    await db.execute(
        """
        INSERT INTO price_performance (sender_id, menu_id, price_performance_value)
        VALUES ($1, $2, $3)
        ON CONFLICT (sender_id, menu_id)
        DO UPDATE SET price_performance_value = EXCLUDED.price_performance_value, updated_at = now()
        """,
        sender_id, menu_id, value,
    )


async def get_user_price_performance(db: DB, menu_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU yemeğe verdiği fiyat/performans (varsa). Yoksa None."""
    row = await db.fetchrow(
        "SELECT price_performance_value FROM price_performance WHERE menu_id = $1 AND sender_id = $2",
        menu_id, sender_id,
    )
    return row["price_performance_value"] if row is not None else None


# menu_comments'ten dışarı verilen kolonlar (labels/classified NLP'nin iç alanları — verilmez).
_COMMENT_COLS = "comment_id, sender_id, comment, created_at"


async def add_comment(pool: asyncpg.Pool, menu_id: UUID, sender_id: UUID, comment: str) -> asyncpg.Record:
    """Yorumu ekler + menu_stats.count_command'i 1 artırır (tek transaction) → sayaç ANINDA taze.
    classified=false (varsayılan) → NLP Worker sonra labels'ı doldurur. Eklenen yorum satırını döner."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO menu_comments (sender_id, menu_id, comment)
                VALUES ($1, $2, $3)
                RETURNING {_COMMENT_COLS}
                """,
                sender_id, menu_id, comment,
            )
            await conn.execute(
                "UPDATE menu_stats SET count_command = count_command + 1 WHERE menu_id = $1",
                menu_id,
            )
    return row


async def list_comments(db: DB, menu_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """Bir yemeğin yorumları (en yeni önce, sayfalı). Yazar adı/avatarı MOBİLDE User servisinden
    sender_id ile çözülür (database-per-service — burada yalnızca sender_id döner)."""
    return await db.fetch(
        f"""
        SELECT {_COMMENT_COLS} FROM menu_comments
        WHERE menu_id = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        menu_id, limit, offset,
    )


async def get_comment(db: DB, comment_id: UUID) -> asyncpg.Record | None:
    """Tek yorum (sahiplik kontrolü için sender_id + menu_id ile). Yoksa None."""
    return await db.fetchrow(
        "SELECT comment_id, sender_id, menu_id FROM menu_comments WHERE comment_id = $1",
        comment_id,
    )


async def delete_comment(pool: asyncpg.Pool, comment_id: UUID, menu_id: UUID) -> None:
    """Yorumu siler + menu_stats.count_command'i 1 azaltır (0'ın altına düşmez), tek transaction."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM menu_comments WHERE comment_id = $1", comment_id)
            await conn.execute(
                "UPDATE menu_stats SET count_command = GREATEST(count_command - 1, 0) WHERE menu_id = $1",
                menu_id,
            )


async def classify_comment(pool: asyncpg.Pool, comment_id: UUID, labels: list[int]) -> bool:
    """NLP sonucu geri yazar — İDEMPOTENT: yorumu (labels + classified=true) yazar VE
    menu_statistic[3]'ü toplar; AMA yalnızca yorum HENÜZ sınıflandırılmamışsa (çift sayım YOK).

    menu_statistic = [kötü, iyi, belirsiz]. Gruplama ESKİ Menu_Cronjob mantığının BİREBİR aynısı
    (flag dahil): bir yorumda ilk sorun etiketi (0–5) → [0] (kötü, en fazla 1); genel_olumlu (6) →
    [1] (iyi); diğer (7=belirsiz VEYA aynı yorumdaki fazladan sorun etiketleri) → [2] (belirsiz).
    True = yeni sınıflandırıldı."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE menu_comments SET labels = $2, classified = true
                WHERE comment_id = $1 AND classified = false
                RETURNING menu_id
                """,
                comment_id, labels,
            )
            if row is None:
                return False   # zaten sınıflandırılmış (ya da yorum yok) → idempotent no-op
            menu_id = row["menu_id"]
            stat = await conn.fetchrow("SELECT menu_statistic FROM menu_stats WHERE menu_id = $1", menu_id)
            agg = list(stat["menu_statistic"]) if stat is not None else [0, 0, 0]
            flag = True
            for label in labels:
                if flag and label < 6:      # 0–5 = sorun etiketleri → kötü (yorumda 1 kez)
                    flag = False
                    agg[0] += 1
                elif label == 6:            # genel_olumlu → iyi
                    agg[1] += 1
                else:                       # 7 = belirsiz (ve fazladan sorun etiketleri buraya düşer)
                    agg[2] += 1
            await conn.execute(
                "UPDATE menu_stats SET menu_statistic = $2, updated_at = now() WHERE menu_id = $1",
                menu_id, agg,
            )
    return True


async def recompute_stats(db: DB, menu_id: UUID) -> None:
    """menu_stats'ı KAYNAK tablolardan (menu_stars / price_performance / menu_comments) YENİDEN
    hesaplar — idempotent (baştan üretir). Rating/NLP Worker'ın internal ucundan çağrılır.
    menu_stats OYNAK + cache'siz → burayı yazmak menu_items cache'ini ETKİLEMEZ."""
    await db.execute(
        """
        UPDATE menu_stats ms SET
            count_star   = s.cnt,
            total_star   = s.tot,
            average_star = CASE WHEN s.cnt > 0 THEN s.tot / s.cnt ELSE 0 END,
            count_price_performance   = p.cnt,
            total_price_performance   = p.tot,
            average_price_performance = CASE WHEN p.cnt > 0 THEN p.tot / p.cnt ELSE 0 END,
            count_command = c.cnt,
            updated_at    = now()
        FROM
            (SELECT count(*) AS cnt, COALESCE(sum(star_value), 0) AS tot
               FROM menu_stars WHERE menu_id = $1) s,
            (SELECT count(*) AS cnt, COALESCE(sum(price_performance_value), 0) AS tot
               FROM price_performance WHERE menu_id = $1) p,
            (SELECT count(*) AS cnt FROM menu_comments WHERE menu_id = $1) c
        WHERE ms.menu_id = $1
        """,
        menu_id,
    )


async def stats_for(db: DB, menu_ids: list[UUID]) -> dict[str, asyncpg.Record]:
    """menu_id (str) → istatistik satırı (★/fp/yorum). OYNAK veri; cache'LENMEZ, her
    istekte taze çekilir ve router sabit veriye bindirir. Boş liste → boş sözlük."""
    if not menu_ids:
        return {}
    rows = await db.fetch(
        """
        SELECT menu_id, average_star, count_star,
               average_price_performance, count_price_performance, count_command,
               menu_statistic
        FROM menu_stats
        WHERE menu_id = ANY($1::uuid[])
        """,
        menu_ids,
    )
    return {str(r["menu_id"]): r for r in rows}
