"""
Yük testi için sentetik veri üretici (#40).

NEDEN GEREKLİ: 7 işletmelik bir veritabanında ölçülen p95 hiçbir şey ifade etmez —
her sorgu bedava görünür, cache kazancı sıfır çıkar, indeksler devreye girmez.
Ölçüm ancak gerçekçi bir hacimde anlamlıdır.

NEDEN generate_series (uçlardan tek tek yazmak yerine): 5000 işletmeyi HTTP ile
yaratmak dakikalar sürerdi ve ölçtüğümüz şey veri üretimi olurdu. Doğrudan SQL
saniyeler alıyor; şema kısıtları (CHECK, FK, UNIQUE) yine devrede.

⚠️ YALNIZCA yerel/ölçüm veritabanında çalıştır. Üretim verisine dokunmaz ama
gerçek bir DSN verirsen 5000 sahte işletme yazar.

    python -m scripts.load.seed              # 5000 işletme + 20000 menü + oy/yorum
    python -m scripts.load.seed --temizle    # ürettiklerini sil (ad ön ekinden bulur)
"""

import argparse
import asyncio
import os
import sys

import asyncpg

# Uretilen kayitlar bu onekle isaretlenir → temizlik ve gercek veriden ayirt etme.
ONEK = "[YUK] "

# Ankara merkez; isletmeler bunun etrafina ~0.15 derece (~15 km) yayilir.
LAT, LNG = 39.9208, 32.8541


async def uret(business_dsn: str, menu_dsn: str, isletme: int, menu_carpan: int) -> None:
    b = await asyncpg.connect(business_dsn)
    m = await asyncpg.connect(menu_dsn)
    try:
        print(f"{isletme} isletme uretiliyor...")
        await b.execute(
            """
            INSERT INTO businesses
                (business_id, business_name, business_name_lower, description, city, district,
                 latitude, longitude, location, profile_photo, price_level)
            SELECT gen_random_uuid(),
                   $1 || 'Isletme ' || i,
                   lower($1 || 'isletme ' || i),
                   'yuk testi kaydi',
                   lpad(((i % 81) + 1)::text, 2, '0'),
                   'Ilce ' || (i % 20),
                   $2 + (random() - 0.5) * 0.3,
                   $3 + (random() - 0.5) * 0.3,
                   ST_MakePoint($3 + (random() - 0.5) * 0.3,
                                $2 + (random() - 0.5) * 0.3)::geography,
                   'https://ornek/f.jpg',
                   (i % 4) + 1
              FROM generate_series(1, $4) AS i
            """,
            ONEK, LAT, LNG, isletme,
        )

        # stats satirlari: gercek akista da her isletmeyle birlikte aciliyor
        await b.execute(
            """
            INSERT INTO business_stats (business_id)
            SELECT business_id FROM businesses
             WHERE business_name LIKE $1 || '%'
               AND business_id NOT IN (SELECT business_id FROM business_stats)
            """,
            ONEK,
        )

        print("yildiz ve yorumlar...")
        # Her isletmeye 0-30 yildiz. Bazilari dogrulanmis (kademe 1) —
        # #48'in gosterim esigi gercekci calissin.
        await b.execute(
            """
            INSERT INTO business_stars (sender_id, business_id, star_value, verification_level)
            SELECT gen_random_uuid(), b.business_id,
                   (random() * 5)::numeric(2,1),
                   CASE WHEN random() < 0.4 THEN 1 ELSE 0 END
              FROM businesses b,
                   generate_series(1, (random() * 30)::int) g
             WHERE b.business_name LIKE $1 || '%'
            """,
            ONEK,
        )
        await b.execute(
            """
            INSERT INTO business_comments (sender_id, business_id, comment, classified, labels)
            SELECT gen_random_uuid(), b.business_id,
                   'Yuk testi yorumu ' || g,
                   true,
                   ARRAY[0,0,0,0,0,0,1,0]
              FROM businesses b,
                   generate_series(1, (random() * 10)::int) g
             WHERE b.business_name LIKE $1 || '%'
            """,
            ONEK,
        )

        # Sayaclari kaynak tablodan yeniden uret (recompute'un yaptigi isin toplu hali)
        await b.execute(
            """
            UPDATE business_stats bs SET
                count_star = s.cnt, total_star = s.tot,
                average_star = CASE WHEN s.cnt > 0 THEN s.tot / s.cnt ELSE 0 END,
                count_star_verified = s.cnt_v, total_star_verified = s.tot_v,
                average_star_verified = CASE WHEN s.cnt_v > 0 THEN s.tot_v / s.cnt_v ELSE 0 END,
                count_comments = c.cnt,
                updated_at = now()
            FROM (SELECT business_id, count(*) cnt, coalesce(sum(star_value),0) tot,
                         count(*) FILTER (WHERE verification_level > 0) cnt_v,
                         coalesce(sum(star_value) FILTER (WHERE verification_level > 0),0) tot_v
                    FROM business_stars GROUP BY business_id) s,
                 (SELECT business_id, count(*) cnt FROM business_comments GROUP BY business_id) c
            WHERE bs.business_id = s.business_id AND bs.business_id = c.business_id
            """,
        )

        idler = await b.fetch(
            "SELECT business_id FROM businesses WHERE business_name LIKE $1 || '%'", ONEK,
        )
        bids = [r["business_id"] for r in idler]
        print(f"{len(bids)} isletme hazir. {len(bids) * menu_carpan} menu ogesi uretiliyor...")

        await m.execute(
            """
            INSERT INTO menu_items
                (menu_id, business_id, food_name, food_description, food_price,
                 food_photo_url, category_ids, active)
            SELECT gen_random_uuid(), b, $2 || 'Yemek ' || g,
                   'yuk testi', 50 + random() * 400, 'https://ornek/y.jpg',
                   ARRAY[(g % 12) + 1], true
              FROM unnest($1::uuid[]) b, generate_series(1, $3) g
            """,
            bids, ONEK, menu_carpan,
        )
        await m.execute(
            """
            INSERT INTO menu_stats (menu_id)
            SELECT menu_id FROM menu_items
             WHERE food_name LIKE $1 || '%'
               AND menu_id NOT IN (SELECT menu_id FROM menu_stats)
            """,
            ONEK,
        )

        say_b = await b.fetchval("SELECT count(*) FROM businesses")
        say_s = await b.fetchval("SELECT count(*) FROM business_stars")
        say_c = await b.fetchval("SELECT count(*) FROM business_comments")
        say_m = await m.fetchval("SELECT count(*) FROM menu_items")
        print(f"\nZEMIN: {say_b} isletme · {say_s} yildiz · {say_c} yorum · {say_m} menu ogesi")
    finally:
        await b.close()
        await m.close()


async def temizle(business_dsn: str, menu_dsn: str) -> None:
    b = await asyncpg.connect(business_dsn)
    m = await asyncpg.connect(menu_dsn)
    try:
        n = await m.execute("DELETE FROM menu_items WHERE food_name LIKE $1 || '%'", ONEK)
        print("menu:", n)
        # businesses silinince stars/comments/stats CASCADE ile gider
        n = await b.execute("DELETE FROM businesses WHERE business_name LIKE $1 || '%'", ONEK)
        print("business:", n)
    finally:
        await b.close()
        await m.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Yuk testi verisi (#40)")
    ap.add_argument("--isletme", type=int, default=5000)
    ap.add_argument("--menu-carpan", type=int, default=4, help="isletme basina menu ogesi")
    ap.add_argument("--temizle", action="store_true")
    a = ap.parse_args()

    bdsn = os.getenv("BUSINESS_DB_URL", "postgresql://lezzet:lezzet@localhost:5433/business_db")
    mdsn = os.getenv("MENU_DB_URL", "postgresql://lezzet:lezzet@localhost:5433/menu_db")
    for dsn in (bdsn, mdsn):
        if "_test_db" in dsn:
            print("HATA: test veritabanina yuk verisi yazilmaz.")
            return 2

    if a.temizle:
        asyncio.run(temizle(bdsn, mdsn))
    else:
        asyncio.run(uret(bdsn, mdsn, a.isletme, a.menu_carpan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
