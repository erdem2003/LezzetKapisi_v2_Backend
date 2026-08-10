"""cities / districts tabloları — coğrafi referans (ham SQL, asyncpg).

Statik veri (81 il + ilçeler, seed ile dolduruldu). İl→ilçe cascading:
önce iller listelenir, il seçilince o ilin ilçeleri gelir.
"""

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def list_cities(db: DB) -> list[asyncpg.Record]:
    """Tüm iller (plaka + ad), ada göre sıralı."""
    return await db.fetch("SELECT plate, city_name FROM cities ORDER BY city_name")


async def list_districts(db: DB, plate: str) -> list[asyncpg.Record]:
    """Bir ilin (plaka) ilçeleri, ada göre sıralı."""
    return await db.fetch(
        "SELECT district_id, district_name FROM districts WHERE city_plate = $1 ORDER BY district_name",
        plate,
    )
