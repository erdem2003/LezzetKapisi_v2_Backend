"""businesses (SABİT profil) + business_stats (OYNAK sayaçlar) — ham SQL (asyncpg).

SABİT ↔ OYNAK ayrımı (menu_items ↔ menu_stats deseninin aynısı):
  - businesses      : profil (isim/konum/foto...) → CACHE'lenebilir, PATCH'te invalidate.
  - business_stats  : yıldız/yorum/tık/labels → cache'siz, her istekte TAZE bindirilir.

location (geography) alanı latitude/longitude'dan TÜRETİLİR:
    location = ST_MakePoint(longitude, latitude)::geography
Enlem/boylam verilmemişse location NULL kalır (yakınlık sorgusunda dışta kalır).
business_name_lower da business_name'den türetilir (aramada büyük/küçük harf farkını yok eder).
"""

from uuid import UUID

import asyncpg

# Pool da Connection da fetch/execute'e sahip; ikisini de kabul ederiz.
DB = asyncpg.Pool | asyncpg.Connection

# BusinessOut'un SABİT kısmı (location/geography HARİÇ — iç alan). Oynak sayaçlar business_stats'ta.
_COLS = """
    business_id, business_name, description, city, district, address,
    latitude, longitude, profile_photo, created_at
"""

# business_stats — OYNAK alanlar (router her istekte taze bindirir).
_STAT_COLS = "average_star, total_star, count_star, count_comments, count_clicks, labels"


async def create_business(
    pool: asyncpg.Pool,
    business_id: UUID,
    *,
    business_name: str,
    description: str | None,
    city: str,
    district: str | None,
    address: str | None,
    latitude: float | None,
    longitude: float | None,
    profile_photo: str | None,
) -> asyncpg.Record | None:
    """Kişiselleştirme: profil satırını + business_stats 1:1 boş satırını oluşturur (tek
    transaction). business_id (=sub) PK olduğu için zaten varsa ON CONFLICT DO NOTHING → None
    döner (çağıran 409 verir); o durumda stats satırı da açılmaz."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO businesses (
                    business_id, business_name, business_name_lower, description, city,
                    district, address, latitude, longitude, location, profile_photo
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9,
                    CASE WHEN $8::double precision IS NOT NULL AND $9::double precision IS NOT NULL
                         THEN ST_MakePoint($9, $8)::geography ELSE NULL END,
                    $10
                )
                ON CONFLICT (business_id) DO NOTHING
                RETURNING {_COLS}
                """,
                business_id, business_name, business_name.lower(), description, city,
                district, address, latitude, longitude, profile_photo,
            )
            if row is None:                       # profil zaten var → stats açma
                return None
            await conn.execute("INSERT INTO business_stats (business_id) VALUES ($1)", business_id)
    return row


async def get_business_by_id(db: DB, business_id: UUID) -> asyncpg.Record | None:
    """Tek işletmenin SABİT profilini getirir (tıklama SAYMAZ — /me, sahip kontrolü, detay cache
    miss'i için). Oynak sayaçlar router'da business_stats'tan bindirilir. Yoksa None."""
    return await db.fetchrow(
        f"SELECT {_COLS} FROM businesses WHERE business_id = $1",
        business_id,
    )


async def click_and_get_stats(db: DB, business_id: UUID) -> asyncpg.Record | None:
    """Detay görüntüleme: business_stats.count_clicks + 1 yapar ve GÜNCEL oynak sayaçları döner.
    Profil (sabit) cache'ten gelir; bu yalnızca oynak kısmı tazeler + tıkı sayar. Stats satırı
    yoksa (bozuk veri) None."""
    return await db.fetchrow(
        f"""
        UPDATE business_stats SET count_clicks = count_clicks + 1
        WHERE business_id = $1
        RETURNING {_STAT_COLS}
        """,
        business_id,
    )


async def stats_for(db: DB, business_ids: list[UUID]) -> dict[str, asyncpg.Record]:
    """business_id (str) → oynak sayaç satırı. Liste uçları (ile-göre/nearby/arama) için:
    router sabit satırlara TAZE stats bindirir. Boş liste → boş sözlük."""
    if not business_ids:
        return {}
    rows = await db.fetch(
        f"SELECT business_id, {_STAT_COLS} FROM business_stats WHERE business_id = ANY($1::uuid[])",
        business_ids,
    )
    return {str(r["business_id"]): r for r in rows}


async def update_business(
    db: DB,
    business_id: UUID,
    *,
    business_name: str,
    description: str | None,
    city: str,
    district: str | None,
    address: str | None,
    latitude: float | None,
    longitude: float | None,
    profile_photo: str | None,
) -> asyncpg.Record | None:
    """SABİT alanların TAMAMINI yazar (çağıran, mevcut satırla birleştirip verir → kısmi PATCH
    etkisi). location ve business_name_lower yeniden türetilir. Oynak sayaçlara DOKUNMAZ."""
    return await db.fetchrow(
        f"""
        UPDATE businesses SET
            business_name       = $2,
            business_name_lower = $3,
            description         = $4,
            city                = $5,
            district            = $6,
            address             = $7,
            latitude            = $8,
            longitude           = $9,
            location            = CASE WHEN $8::double precision IS NOT NULL AND $9::double precision IS NOT NULL
                                       THEN ST_MakePoint($9, $8)::geography ELSE NULL END,
            profile_photo       = $10
        WHERE business_id = $1
        RETURNING {_COLS}
        """,
        business_id, business_name, business_name.lower(), description, city,
        district, address, latitude, longitude, profile_photo,
    )


async def upsert_star(db: DB, business_id: UUID, sender_id: UUID, star_value: float) -> None:
    """Kullanıcının bir işletmeye yıldızı — UNIQUE(sender_id, business_id) → tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron, idempotent).
    Kullanıcı 5→2'ye çevirirse ON CONFLICT aynı satırı günceller (yeni satır açılmaz) → sayım bozulmaz."""
    await db.execute(
        """
        INSERT INTO business_stars (sender_id, business_id, star_value)
        VALUES ($1, $2, $3)
        ON CONFLICT (sender_id, business_id)
        DO UPDATE SET star_value = EXCLUDED.star_value, updated_at = now()
        """,
        sender_id, business_id, star_value,
    )


# --- Yorumlar -----------------------------------------------------------------

_COMMENT_COLS = "comment_id, sender_id, comment, created_at"


async def add_comment(pool: asyncpg.Pool, business_id: UUID, sender_id: UUID, comment: str) -> asyncpg.Record:
    """Yorumu ekler + business_stats.count_comments'i 1 artırır (tek transaction). classified=false
    (varsayılan) → NLP Worker sonra labels'ı doldurur. Eklenen yorum satırını döner."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO business_comments (sender_id, business_id, comment)
                VALUES ($1, $2, $3)
                RETURNING {_COMMENT_COLS}
                """,
                sender_id, business_id, comment,
            )
            await conn.execute(
                "UPDATE business_stats SET count_comments = count_comments + 1 WHERE business_id = $1",
                business_id,
            )
    return row


async def list_comments(db: DB, business_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """Bir işletmenin yorumları (en yeni önce, sayfalı)."""
    return await db.fetch(
        f"""
        SELECT {_COMMENT_COLS} FROM business_comments
        WHERE business_id = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        business_id, limit, offset,
    )


async def get_comment(db: DB, comment_id: UUID) -> asyncpg.Record | None:
    """Tek yorum (sahiplik kontrolü için sender_id + business_id ile). Yoksa None."""
    return await db.fetchrow(
        "SELECT comment_id, sender_id, business_id FROM business_comments WHERE comment_id = $1",
        comment_id,
    )


async def delete_comment(pool: asyncpg.Pool, comment_id: UUID, business_id: UUID) -> None:
    """Yorumu siler + business_stats.count_comments'i 1 azaltır (0'ın altına düşmez), tek transaction.
    (NLP sonrası labels sayaçlarının düşürülmesi ayrı dilim — şimdilik etiket yok.)"""
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM business_comments WHERE comment_id = $1", comment_id)
            await conn.execute(
                "UPDATE business_stats SET count_comments = GREATEST(count_comments - 1, 0) WHERE business_id = $1",
                business_id,
            )


async def classify_comment(pool: asyncpg.Pool, comment_id: UUID, labels: list[int]) -> bool:
    """NLP sonucu geri yazar — İDEMPOTENT: yorumu (labels + classified=true) yazar VE
    business_stats.labels[8] sayaçlarına ekler; AMA yalnızca yorum HENÜZ sınıflandırılmamışsa.
    Aynı event 2 kez işlenirse ikinci sefer no-op (çift sayım YOK). True = yeni sınıflandırıldı.

    Not: labels aggregation ARTIMLI olduğu için (Rating'in baştan-hesabının aksine) idempotanslık
    'classified=false' koşuluyla sağlanır — koşul tutmazsa satır dönmez, sayaç artmaz."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE business_comments SET labels = $2, classified = true
                WHERE comment_id = $1 AND classified = false
                RETURNING business_id
                """,
                comment_id, labels,
            )
            if row is None:
                return False   # zaten sınıflandırılmış (ya da yorum yok) → idempotent no-op
            business_id = row["business_id"]
            stat = await conn.fetchrow(
                "SELECT labels FROM business_stats WHERE business_id = $1", business_id,
            )
            agg = list(stat["labels"]) if stat is not None else [0] * 8
            for idx in labels:
                if 0 <= idx < len(agg):
                    agg[idx] += 1
            await conn.execute(
                "UPDATE business_stats SET labels = $2, updated_at = now() WHERE business_id = $1",
                business_id, agg,
            )
    return True


async def get_user_star(db: DB, business_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU işletmeye verdiği yıldız (varsa). Yoksa None (henüz oy vermemiş).
    Mobil, işletme sayfasını açınca 'önceki oyunu dolu göstermek' için çağırır."""
    row = await db.fetchrow(
        "SELECT star_value FROM business_stars WHERE business_id = $1 AND sender_id = $2",
        business_id, sender_id,
    )
    return row["star_value"] if row is not None else None


async def recompute_stats(db: DB, business_id: UUID) -> None:
    """business_stats'taki YILDIZ sayaçlarını KAYNAK tablodan (business_stars) YENİDEN hesaplar —
    idempotent (baştan üretir; artımlı DEĞİL → 5→2 oy değişimi doğru yansır). Rating Worker'ın
    internal ucundan çağrılır.

    YALNIZCA yıldız alanlarına dokunur (count_star/total_star/average_star); count_comments/labels
    NLP Worker'ın/uygulama mantığının alanıdır, count_clicks detay görüntülemede artar → ELLENMEZ."""
    await db.execute(
        """
        UPDATE business_stats bs SET
            count_star   = s.cnt,
            total_star   = s.tot,
            average_star = CASE WHEN s.cnt > 0 THEN s.tot / s.cnt ELSE 0 END,
            updated_at   = now()
        FROM (SELECT count(*) AS cnt, COALESCE(sum(star_value), 0) AS tot
                FROM business_stars WHERE business_id = $1) s
        WHERE bs.business_id = $1
        """,
        business_id,
    )


async def list_by_city(db: DB, city: str, limit: int, offset: int) -> list[asyncpg.Record]:
    """Bir ildeki (plaka) işletmelerin SABİT profili, en yeni önce, sayfalı. Oynak sayaçlar
    router'da business_stats'tan toplu bindirilir (stats_for)."""
    return await db.fetch(
        f"""
        SELECT {_COLS} FROM businesses
        WHERE city = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        city, limit, offset,
    )


async def list_nearby(
    db: DB, lat: float, lng: float, radius_m: int, limit: int,
) -> list[asyncpg.Record]:
    """Verilen (lat,lng) merkezinin radius_m METRE yarıçapındaki işletmeler, EN YAKIN önce.
    SABİT profil + mesafe_m döner; oynak sayaçlar router'da bindirilir.

    PostGIS:
      - ST_MakePoint(lng, lat)::geography  → aranan merkez nokta (DİKKAT: önce boylam, sonra enlem).
      - ST_DWithin(location, merkez, r)     → GIST index'i kullanır; r metre içindekileri FİLTRELER.
      - ST_Distance(location, merkez)       → gerçek küresel mesafe (metre) → sıralama + mesafe_m.
    location NULL olan (konumsuz) işletmeler dışta kalır.
    """
    return await db.fetch(
        f"""
        SELECT {_COLS},
               ST_Distance(location, ST_MakePoint($2, $1)::geography) AS mesafe_m
        FROM businesses
        WHERE location IS NOT NULL
          AND ST_DWithin(location, ST_MakePoint($2, $1)::geography, $3)
        ORDER BY mesafe_m
        LIMIT $4
        """,
        lat, lng, radius_m, limit,
    )


# --- Curated (ana sayfa rafları) ---------------------------------------------
# Ana sayfadaki "Keşfet" rafları. SABİT profil kolonları (b. önekli, _COLS ile aynı) döner;
# oynak sayaçlar router'da _attach_stats ile TAZE bindirilir (liste uçlarının aynı deseni).
# city None → "Tümü" (il filtresi yok). MIN_RATED: tek 5 yıldızın listeyi ele geçirmesini önler
# (dev verisi az → 1; ölçekte 3-5 yapılabilir).
_CURATED_COLS = (
    "b.business_id, b.business_name, b.description, b.city, b.district, b.address, "
    "b.latitude, b.longitude, b.profile_photo, b.created_at"
)
MIN_RATED = 1


async def curated(db: DB, kind: str, city: str | None, limit: int) -> list[asyncpg.Record]:
    """Ana sayfa rafı. kind:
       - top_rated       → en yüksek ortalama yıldız (en az MIN_RATED oy).
       - most_commented  → en çok yorumlanan (>0).
       - rising          → SON 7 GÜNDE en çok yeni oy+yorum alan (gerçek 'yükseliş'; 0 aktivite düşer).
    Bilinmeyen kind → boş liste."""
    if kind == "top_rated":
        return await db.fetch(
            f"""
            SELECT {_CURATED_COLS}
            FROM businesses b JOIN business_stats s USING (business_id)
            WHERE ($1::text IS NULL OR b.city = $1) AND s.count_star >= {MIN_RATED}
            ORDER BY s.average_star DESC, s.count_star DESC
            LIMIT $2
            """,
            city, limit,
        )
    if kind == "most_commented":
        return await db.fetch(
            f"""
            SELECT {_CURATED_COLS}
            FROM businesses b JOIN business_stats s USING (business_id)
            WHERE ($1::text IS NULL OR b.city = $1) AND s.count_comments > 0
            ORDER BY s.count_comments DESC
            LIMIT $2
            """,
            city, limit,
        )
    if kind == "rising":
        return await db.fetch(
            f"""
            SELECT * FROM (
                SELECT {_CURATED_COLS},
                       (COALESCE((SELECT count(*) FROM business_stars st
                                  WHERE st.business_id = b.business_id
                                    AND st.created_at > now() - interval '7 days'), 0)
                      + COALESCE((SELECT count(*) FROM business_comments c
                                  WHERE c.business_id = b.business_id
                                    AND c.created_at > now() - interval '7 days'), 0)) AS activity
                FROM businesses b
                WHERE ($1::text IS NULL OR b.city = $1)
            ) t
            WHERE t.activity > 0
            ORDER BY t.activity DESC
            LIMIT $2
            """,
            city, limit,
        )
    return []


async def ids_by_city(db: DB, city: str) -> list[UUID]:
    """Bir ildeki (plaka) tüm işletme id'leri — menü servisinin aggregator'ı (şehir→id'ler→menü)
    için internal uçtan çağrılır. Boş il → boş liste."""
    rows = await db.fetch("SELECT business_id FROM businesses WHERE city = $1", city)
    return [r["business_id"] for r in rows]


# Arama sıralaması — kullanıcı çipten seçer. Değerler WHITELIST (SQL'e gömülür; parametre DEĞİL,
# o yüzden enjeksiyon yok — yalnızca bu sabit sözlükteki ifadeler kullanılır).
_SEARCH_SORT = {
    "name": "b.business_name_lower",                       # varsayılan (alfabetik)
    "rating": "s.average_star DESC, s.count_star DESC",    # puana göre
    "comments": "s.count_comments DESC",                  # yoruma göre
}


async def search_by_name(
    db: DB, q: str, limit: int, offset: int, city: str | None = None, sort: str = "name",
) -> list[asyncpg.Record]:
    """İsimle arama (büyük/küçük harf duyarsız, 'içeren') + opsiyonel ŞEHİR filtresi + SIRALAMA.
    business_stats JOIN'lenir (puana/yoruma göre sıralama + router'ın _attach_stats'ıyla aynı şekil).
    city None → tüm iller. sort ∈ {name, rating, comments} (bilinmeyen → name).

    Not: '%q%' (içeren) araması btree index'i KULLANAMAZ → şimdilik seq scan. Ölçek büyüyünce
    pg_trgm (GIN) index'i eklenir; scaling fazına ertelendi.
    """
    order = _SEARCH_SORT.get(sort, _SEARCH_SORT["name"])
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS}
        FROM businesses b JOIN business_stats s USING (business_id)
        WHERE b.business_name_lower LIKE '%' || lower($1) || '%'
          AND ($4::text IS NULL OR b.city = $4)
        ORDER BY {order}
        LIMIT $2 OFFSET $3
        """,
        q, limit, offset, city,
    )
