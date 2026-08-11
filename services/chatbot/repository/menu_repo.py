"""
menu_db üzerinde SALT OKUNUR sorgular (ham SQL, asyncpg).

TASARIM — TEK ESNEK SORGU:
  v1'de her kombinasyon için ayrı fonksiyon vardı (en ucuz, en ucuz+kategori,
  en ucuz+işletme, en yüksek puan, en yüksek puan+kategori ...). Kombinasyon
  sayısı çarpım gibi büyüyordu: 7 sıralama × 3 filtre = 21 fonksiyon.

  Burada sıralama ve filtreler PARAMETRE. Yeni bir kombinasyon SQL yazmayı değil,
  bir argüman geçmeyi gerektiriyor.

GÜVENLİK: filtre DEĞERLERİ her zaman $1,$2... ile bağlanır; SQL'e yalnızca
sıralama ifadesi metin olarak girer ve o da SABİT bir sözlükten (`_SIRALAMA`)
seçilir — dışarıdan gelen metin asla SQL'e yazılmaz.

ORTAK ALAN KÜMESİ: tüm yemek sorguları aynı alanları döndürür; mobil `food_list`
tipinde hep aynı kartı çiziyor, alanlar sorgudan sorguya değişemez.
"""

from uuid import UUID

_FOOD_SELECT = """
    SELECT m.menu_id, m.business_id, m.food_name, m.food_description,
           m.food_price, m.food_photo_url, m.category_ids, m.active,
           COALESCE(s.average_star, 0)              AS average_star,
           COALESCE(s.count_star, 0)                AS count_star,
           COALESCE(s.average_price_performance, 0) AS average_price_performance,
           COALESCE(s.count_command, 0)             AS count_command
    FROM menu_items m
    LEFT JOIN menu_stats s ON s.menu_id = m.menu_id
"""

# Sıralama adı → SQL. Sabit sözlük: modelden gelen bir metin buraya giremez.
_SIRALAMA = {
    "ucuz":       "m.food_price ASC",
    "pahali":     "m.food_price DESC",
    "puan":       "s.average_star DESC NULLS LAST",
    "fp":         "s.average_price_performance DESC NULLS LAST",
    "yorum":      "s.count_command DESC NULLS LAST",
    "yeni":       "m.created_at DESC",
    "rastgele":   "random()",
}

# Hangi sıralamada hangi oy sayacı anlamlı: tek oyla zirveye çıkmayı engellemek için.
_OY_SUTUNU = {"puan": "s.count_star", "fp": "s.count_price_performance"}


async def _fetch(pool, sql: str, *args) -> list[dict]:
    rows = await pool.fetch(sql, *args)
    return [dict(r) for r in rows]


async def all_categories(pool) -> list[dict]:
    return await _fetch(pool, "SELECT food_id, food_name FROM food_categories ORDER BY food_name")


async def category_by_name(pool, ad: str) -> "dict | None":
    """"pide" → {"food_id": 5, ...}. Kısmi eşleşme: model "pideler" diyebilir."""
    row = await pool.fetchrow(
        "SELECT food_id, food_name FROM food_categories "
        "WHERE food_name ILIKE $1 ORDER BY length(food_name) LIMIT 1",
        f"%{ad.strip()}%",
    )
    return dict(row) if row else None


async def list_foods(
    pool,
    *,
    siralama: str = "puan",
    limit: int = 5,
    category_id: "int | None" = None,
    business_ids: "list[UUID] | None" = None,
    min_price: "float | None" = None,
    max_price: "float | None" = None,
    text: "str | None" = None,
    min_votes: int = 0,
) -> list[dict]:
    """Filtrelenmiş + sıralanmış yemek listesi. Tüm yemek tool'ları bunu kullanır."""
    args: list = []

    def bagla(deger) -> str:
        args.append(deger)
        return f"${len(args)}"

    kosullar = ["m.active = true"]           # pasif yemek kullanıcıya gösterilmez
    if category_id:
        kosullar.append(f"m.category_ids @> ARRAY[{bagla(category_id)}]::int[]")
    if business_ids:
        kosullar.append(f"m.business_id = ANY({bagla(business_ids)}::uuid[])")
    if min_price is not None:
        kosullar.append(f"m.food_price >= {bagla(min_price)}")
    if max_price is not None:
        kosullar.append(f"m.food_price <= {bagla(max_price)}")
    if text:
        kosullar.append(f"m.food_name ILIKE {bagla(f'%{text}%')}")

    oy_sutunu = _OY_SUTUNU.get(siralama)
    if oy_sutunu and min_votes:
        kosullar.append(f"COALESCE({oy_sutunu}, 0) >= {bagla(min_votes)}")

    sql = (
        f"{_FOOD_SELECT} WHERE {' AND '.join(kosullar)} "
        f"ORDER BY {_SIRALAMA.get(siralama, _SIRALAMA['puan'])} "
        f"LIMIT {bagla(limit)}"
    )
    return await _fetch(pool, sql, *args)


async def foods_by_ids(pool, menu_ids: list[UUID]) -> list[dict]:
    """Karşılaştırma için: verilen menü id'lerinin tamamını getirir."""
    return await _fetch(pool, f"{_FOOD_SELECT} WHERE m.menu_id = ANY($1::uuid[])", menu_ids)


async def business_ids_by_category(pool, category_id: int, limit: int = 100) -> list[str]:
    """Bir kategoride yemeği OLAN işletmelerin id'leri.

    "Ankara'da pizzacılar" sorusunun ilk adımı: işletmelerin kategorisi YOKTUR,
    kategori menüdeki yemektedir. Bu yüzden önce menu_db'den id'ler toplanır,
    sonra business_db'den işletmeler çekilir (iki veritabanına dokunan tek akış).
    """
    rows = await pool.fetch(
        """
        SELECT DISTINCT business_id
        FROM menu_items
        WHERE active = true AND category_ids @> ARRAY[$1]::int[]
        LIMIT $2
        """,
        category_id, limit,
    )
    return [str(r["business_id"]) for r in rows]
