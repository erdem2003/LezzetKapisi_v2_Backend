"""
Sosyal keşif sorguları — "arkadaşlarının puanı" ve "arkadaş aktivitesi" (Faz 8 / #65).

Arkadaş listesi BU VERİTABANINDA YOK: message servisinden id listesi olarak gelir
(bkz. services/business/message_client.py). Burada yalnızca "şu id'ler" filtresiyle
kendi tablolarımızı sorguluyoruz — cross-DB JOIN yok, `= ANY($1)` var.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def arkadas_yildizlari(db: DB, business_id: UUID, friend_ids: list[UUID]) -> asyncpg.Record | None:
    """Bir işletmeye ARKADAŞLARIN verdiği ortalama + kaç arkadaş.

    Boş liste erken döner: `= ANY('{}')` çalışır ama gereksiz bir sorgudur."""
    if not friend_ids:
        return None
    return await db.fetchrow(
        """
        SELECT round(avg(star_value)::numeric, 2)::float AS ortalama,
               count(*)                                   AS adet
        FROM business_stars
        WHERE business_id = $1 AND sender_id = ANY($2::uuid[])
        """,
        business_id, friend_ids,
    )


async def arkadas_yildiz_detayi(
    db: DB, business_id: UUID, friend_ids: list[UUID], limit: int = 5
) -> list[asyncpg.Record]:
    """Hangi arkadaş kaç vermiş (en yeni önce). İsimleri mobil user servisinden çözer."""
    if not friend_ids:
        return []
    return await db.fetch(
        """
        SELECT sender_id, star_value, updated_at
        FROM business_stars
        WHERE business_id = $1 AND sender_id = ANY($2::uuid[])
        ORDER BY updated_at DESC
        LIMIT $3
        """,
        business_id, friend_ids, limit,
    )


async def arkadas_aktivitesi(
    db: DB, friend_ids: list[UUID], limit: int = 30
) -> list[asyncpg.Record]:
    """Arkadaşların son hareketleri: yıldız ve yorum, tek akışta (en yeni önce).

    İki tablo UNION ALL ile birleşiyor çünkü akış tek sıralı liste olarak gösteriliyor;
    iki ayrı istek atıp mobilde birleştirmek sayfalamayı bozardı."""
    if not friend_ids:
        return []
    return await db.fetch(
        """
        SELECT * FROM (
            SELECT 'star'::text  AS tur, s.sender_id, s.business_id, b.business_name,
                   b.profile_photo, s.star_value, NULL::text AS comment, s.updated_at AS olay_at
            FROM business_stars s
            JOIN businesses b ON b.business_id = s.business_id
            WHERE s.sender_id = ANY($1::uuid[])
            UNION ALL
            SELECT 'comment'::text, c.sender_id, c.business_id, b.business_name,
                   b.profile_photo, NULL::double precision, c.comment, c.created_at
            FROM business_comments c
            JOIN businesses b ON b.business_id = c.business_id
            WHERE c.sender_id = ANY($1::uuid[])
        ) akis
        ORDER BY olay_at DESC
        LIMIT $2
        """,
        friend_ids, limit,
    )
