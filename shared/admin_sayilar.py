"""
Faz 9 · F3 — admin istatistik paneli için ortak sayma yardımcısı.

Her servis KENDİ veritabanında sayar (database-per-service); auth toplayıcısı bu
sonuçları iç HTTP ile birleştirir. Canlıda Prometheus olmadığı için pano doğrudan
veritabanı sayılarına dayanır — ucuz sorgular, auth tarafında 5 dk cache'lenir.

Tablo/koşul adları YALNIZ bu projedeki sabitlerden gelir (kullanıcı girdisi değil),
bu yüzden f-string SQL güvenli; gün sayısı parametre olarak geçer.
"""

import asyncpg

# Günlük seri Türkiye saatiyle kesilir: gece 01:00'deki yorum "dün"e yazılmasın.
_TZ = "Europe/Istanbul"


async def metrik(db: asyncpg.Pool, tablo: str, gun: int, kosul: str = "true",
                 zaman: str = "created_at") -> dict:
    """{toplam, donem, onceki, gunluk[gun]} — `donem` son `gun` gün, `onceki` ondan önceki
    aynı uzunluktaki dönem (mobil trend yüzdesi için), `gunluk` eskiden yeniye sayılar."""
    r = await db.fetchrow(
        f"""
        SELECT count(*) AS toplam,
               count(*) FILTER (WHERE {zaman} >= now() - make_interval(days => $1)) AS donem,
               count(*) FILTER (WHERE {zaman} <  now() - make_interval(days => $1)
                                  AND {zaman} >= now() - make_interval(days => 2 * $1)) AS onceki
          FROM {tablo} WHERE {kosul}
        """,
        gun,
    )
    seri = await db.fetch(
        f"""
        SELECT g.gun, count(t.{zaman}) AS sayi
          FROM generate_series((now() AT TIME ZONE '{_TZ}')::date - ($1 - 1),
                               (now() AT TIME ZONE '{_TZ}')::date, interval '1 day') AS g(gun)
          LEFT JOIN {tablo} t
                 ON ({kosul}) AND (t.{zaman} AT TIME ZONE '{_TZ}')::date = g.gun::date
         GROUP BY g.gun ORDER BY g.gun
        """,
        gun,
    )
    return {"toplam": r["toplam"], "donem": r["donem"], "onceki": r["onceki"],
            "gunluk": [s["sayi"] for s in seri]}


async def say(db: asyncpg.Pool, sql: str, *args) -> int:
    return int(await db.fetchval(sql, *args) or 0)
