"""
business_db üzerinde SALT OKUNUR sorgular (ham SQL, asyncpg).

menu_repo ile aynı tasarım: sıralama ve filtreler PARAMETRE, tek esnek sorgu.
Filtre değerleri her zaman bağlanır; sıralama sabit sözlükten seçilir.

v2'ye ÖZEL: `location geography(Point,4326)` sayesinde yakınlık sorguları
mümkün — v1'de (Firestore) bu yoktu, chatbot "yakınımdaki" sorusunu hiç
cevaplayamıyordu.
"""

from uuid import UUID

_BUSINESS_SELECT = """
    SELECT b.business_id, b.business_name, b.description, b.city, b.district,
           b.address, b.latitude, b.longitude, b.profile_photo,
           COALESCE(t.average_star, 0)    AS average_star,
           COALESCE(t.count_star, 0)      AS count_star,
           COALESCE(t.count_comments, 0)  AS count_comments,
           COALESCE(t.labels, '{0,0,0,0,0,0,0,0}') AS labels
    FROM businesses b
    LEFT JOIN business_stats t ON t.business_id = b.business_id
"""

_SIRALAMA = {
    "puan":     "t.average_star DESC NULLS LAST",
    "oy":       "t.count_star DESC NULLS LAST",       # en çok OY alan (ortalamadan farklı)
    "yorum":    "t.count_comments DESC NULLS LAST",
    "yeni":     "b.created_at DESC",
    "rastgele": "random()",
    "ad":       "b.business_name ASC",
}


async def _fetch(pool, sql: str, *args) -> list[dict]:
    rows = await pool.fetch(sql, *args)
    return [dict(r) for r in rows]


async def list_businesses(
    pool,
    *,
    siralama: str = "puan",
    limit: int = 5,
    plate: "str | None" = None,
    district: "str | None" = None,
    ids: "list[UUID] | None" = None,
    text: "str | None" = None,
    min_votes: int = 0,
) -> list[dict]:
    """Filtrelenmiş + sıralanmış işletme listesi. Tüm işletme tool'ları bunu kullanır."""
    args: list = []

    def bagla(deger) -> str:
        args.append(deger)
        return f"${len(args)}"

    kosullar: list[str] = []
    if plate:
        kosullar.append(f"b.city = {bagla(plate)}")
    if district:
        kosullar.append(f"b.district ILIKE {bagla(district.strip())}")
    if ids:
        kosullar.append(f"b.business_id = ANY({bagla(ids)}::uuid[])")
    if text:
        kosullar.append(f"b.business_name_lower ILIKE {bagla(f'%{text.strip().lower()}%')}")
    if siralama == "puan" and min_votes:
        kosullar.append(f"COALESCE(t.count_star, 0) >= {bagla(min_votes)}")

    where = f"WHERE {' AND '.join(kosullar)}" if kosullar else ""
    sql = (
        f"{_BUSINESS_SELECT} {where} "
        f"ORDER BY {_SIRALAMA.get(siralama, _SIRALAMA['puan'])} "
        f"LIMIT {bagla(limit)}"
    )
    return await _fetch(pool, sql, *args)


async def find_by_names(pool, names: list[str]) -> list[dict]:
    """Ada göre işletme bulur (birden çok ad tek sorguda).

    v1'deki `get_business_id_by_name(names=[...])` deseni korundu: LLM birden
    çok işletmeyi karşılaştırırken tek çağrıda hepsinin id'sini alsın diye.
    `business_name_lower` index'li olduğu için küçük harfe çevirip arıyoruz.
    """
    kucuk = [n.strip().lower() for n in names if n and n.strip()]
    if not kucuk:
        return []
    return await _fetch(pool, f"{_BUSINESS_SELECT} WHERE b.business_name_lower = ANY($1::text[])", kucuk)


async def by_ids(pool, business_ids: list[UUID]) -> list[dict]:
    return await list_businesses(pool, ids=business_ids, limit=len(business_ids) or 1)


# ---------------------------------------------------------------------------
# Konum (PostGIS) — v2'de YENİ
# ---------------------------------------------------------------------------
async def nearby(pool, lat: float, lng: float, radius_m: int, limit: int) -> list[dict]:
    """Verilen noktanın `radius_m` metre çevresindeki işletmeler, YAKINDAN UZAĞA.

    ST_DWithin yarıçap filtresini (index'ten yararlanır), ST_Distance mesafeyi verir.

    DİKKAT: mesafe alanı SELECT listesine girmeli. `_BUSINESS_SELECT` FROM/JOIN ile
    bitiyor; sonuna virgülle eklemek Postgres tarafından "FROM ..., ROUND(...) AS
    distance_m" (fonksiyon-tablosu) diye AYRIŞTIRILIR: hata vermez ama alan yanıtta
    HİÇ olmaz. Bu yüzden sorgu burada açıkça yazılı.
    """
    return await _fetch(pool, """
        SELECT b.business_id, b.business_name, b.description, b.city, b.district,
               b.address, b.latitude, b.longitude, b.profile_photo,
               COALESCE(t.average_star, 0)    AS average_star,
               COALESCE(t.count_star, 0)      AS count_star,
               COALESCE(t.count_comments, 0)  AS count_comments,
               COALESCE(t.labels, '{0,0,0,0,0,0,0,0}') AS labels,
               ROUND(ST_Distance(b.location, ST_MakePoint($2, $1)::geography)::numeric, 0)::int AS distance_m
        FROM businesses b
        LEFT JOIN business_stats t ON t.business_id = b.business_id
        WHERE b.location IS NOT NULL
          AND ST_DWithin(b.location, ST_MakePoint($2, $1)::geography, $3)
        ORDER BY b.location <-> ST_MakePoint($2, $1)::geography
        LIMIT $4
    """, lat, lng, radius_m, limit)


# ---------------------------------------------------------------------------
# Coğrafi referans (81 il + ilçeler)
# ---------------------------------------------------------------------------
async def all_cities(pool) -> list[dict]:
    return await _fetch(pool, "SELECT plate, city_name FROM cities ORDER BY city_name")


async def districts_of_city(pool, plate: str) -> list[dict]:
    return await _fetch(pool, "SELECT district_id, city_plate, district_name FROM districts "
                              "WHERE city_plate = $1 ORDER BY district_name", plate)


async def city_by_name(pool, name: str) -> "dict | None":
    """"Ankara" → {"plate": "06", ...}. LLM plaka bilmez, şehir adı söyler."""
    row = await pool.fetchrow(
        "SELECT plate, city_name FROM cities WHERE lower(city_name) = lower($1)", name.strip()
    )
    return dict(row) if row else None
