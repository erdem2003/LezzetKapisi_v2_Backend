"""
Sosyal keşif sorguları — "arkadaşlarının puanı" ve "arkadaş aktivitesi" (Faz 8 / #65).

Arkadaş listesi BU VERİTABANINDA YOK: message servisinden id listesi olarak gelir
(bkz. services/business/message_client.py). Burada yalnızca "şu id'ler" filtresiyle
kendi tablolarımızı sorguluyoruz — cross-DB JOIN yok, `= ANY($1)` var.
"""

from datetime import datetime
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
            WHERE c.sender_id = ANY($1::uuid[]) AND c.status = 'visible'
        ) akis
        ORDER BY olay_at DESC
        LIMIT $2
        """,
        friend_ids, limit,
    )


async def akis(
    db: DB,
    yazar_ids: list[UUID],
    *,
    dogrulanmis: bool = False,
    konum: tuple[float, float] | None = None,
    yaricap_m: int = 10_000,
    once: datetime | None = None,
    limit: int = 20,
) -> list[asyncpg.Record]:
    """Sosyal akış (Figma akış-B): yazarların GÖRÜNÜR yorumları, zengin kart verisiyle.

    Yazarın o işletmeye verdiği yıldız aynı satıra LEFT JOIN ile gelir (yıldız/yorum ayrı
    tablolarda; kartta ikisi birlikte görünür). Sayfalama `created_at < once` imleciyle —
    OFFSET yerine imleç, çünkü akışa yeni yorum düştükçe OFFSET aynı kartı iki kez gösterir.
    `konum` (lat, lng) verilirse yalnız `yaricap_m` içindeki işletmeler (GIST indeksi)."""
    if not yazar_ids:
        return []
    kosullar = ["c.sender_id = ANY($1::uuid[])", "c.status = 'visible'"]
    args: list = [yazar_ids]
    if dogrulanmis:
        kosullar.append("c.verified_at_location")
    if once is not None:
        args.append(once)
        kosullar.append(f"c.created_at < ${len(args)}")
    if konum is not None:
        args += [konum[1], konum[0], yaricap_m]
        n = len(args)
        kosullar.append(f"ST_DWithin(b.location, ST_MakePoint(${n - 2}, ${n - 1})::geography, ${n})")
    args.append(limit)
    return await db.fetch(
        f"""
        SELECT c.comment_id, c.sender_id, c.business_id, b.business_name, b.district, b.city,
               b.profile_photo, c.photo_urls, c.verified_at_location, c.labels, c.classified,
               c.comment, c.created_at, s.star_value
        FROM business_comments c
        JOIN businesses b ON b.business_id = c.business_id
        LEFT JOIN business_stars s ON s.business_id = c.business_id AND s.sender_id = c.sender_id
        WHERE {" AND ".join(kosullar)}
        ORDER BY c.created_at DESC
        LIMIT ${len(args)}
        """,
        *args,
    )


async def oneri_kisiler(db: DB, haric_ids: list[UUID], limit: int = 6) -> list[asyncpg.Record]:
    """Akış boşken "Takip etmeye başla" önerileri: son 90 günde en çok görünür yorum yazanlar.

    Arkadaş önerisi için ayrı bir sinyal (ortak arkadaş, rehber) yok; yorum yazan kişi akışı
    canlandıracak kişidir. Kendisi ve zaten arkadaşları `haric_ids` ile dışarıda kalır."""
    return await db.fetch(
        """
        SELECT sender_id, count(*)::int AS yorum_sayisi
        FROM business_comments
        WHERE status = 'visible' AND created_at > now() - interval '90 days'
          AND NOT (sender_id = ANY($1::uuid[]))
        GROUP BY sender_id
        ORDER BY yorum_sayisi DESC, max(created_at) DESC
        LIMIT $2
        """,
        haric_ids, limit,
    )
