"""
Kampanya / duyuru (#35) — ham SQL.

"Bugün 18:00'e kadar %20" gibi kısa ömürlü duyurular. Süresi dolunca KENDİLİĞİNDEN
kaybolur (`expires_at` filtresi) — silinmesi gerekmiyor, cronjob da gerekmiyor.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_COLS = "campaign_id, business_id, title, body, starts_at, expires_at, created_at"


async def create(
    db: DB, business_id: UUID, title: str, body: str | None, expires_at,
) -> asyncpg.Record:
    return await db.fetchrow(
        f"""
        INSERT INTO campaigns (business_id, title, body, expires_at)
        VALUES ($1, $2, $3, $4)
        RETURNING {_COLS}
        """,
        business_id, title, body, expires_at,
    )


async def active_for_business(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    """Bir işletmenin ŞU AN yayında olan kampanyaları.

    Süre filtresi SORGUDA: süresi dolan kampanya silinmiyor, sadece görünmüyor.
    Silmek geçmişi yok ederdi (işletme "geçen ay ne yayınlamıştım?" diyemezdi) ve
    silme işini yapacak bir cronjob gerektirirdi — proje kuralıyla yasak."""
    return await db.fetch(
        f"""
        SELECT {_COLS} FROM campaigns
         WHERE business_id = $1 AND now() BETWEEN starts_at AND expires_at
         ORDER BY created_at DESC
        """,
        business_id,
    )


async def list_own(db: DB, business_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """İşletmenin TÜM kampanyaları (süresi dolmuşlar dâhil) — kendi panelinde görsün."""
    return await db.fetch(
        f"""
        SELECT {_COLS}, (now() BETWEEN starts_at AND expires_at) AS aktif
          FROM campaigns
         WHERE business_id = $1
         ORDER BY created_at DESC
         LIMIT $2 OFFSET $3
        """,
        business_id, limit, offset,
    )


async def feed(
    db: DB, limit: int, city: str | None = None, *, bugun_biten: bool = False,
) -> list[asyncpg.Record]:
    """Ana akış: tüm aktif kampanyalar, en yeni önce. İl verilirse ona göre süzülür.

    İşletme adı + puanı JOIN ile geliyor — kampanya kartı "kim yayınladı" ve "kaç yıldız"
    olmadan anlamsız, üçü de business_db'de, yani mikroservis sınırı ihlal edilmiyor.
    average_star/average_star_verified business_stats'tan (OYNAK sayaç) gelir; bu uç zaten
    CACHE'LENMİYOR (kısa ömürlü kampanya), o yüzden businesses_repo'daki gibi ayrı bir
    _attach_stats çağrısına gerek yok — tek JOIN'de taze gelir.

    bugun_biten: expires_at'ı BUGÜN içinde kalan kampanyalar (mobil "Bugün biten" sekmesi);
    search_by_name'deki ($N::type IS NULL OR ...) opsiyonel filtre desenin aynısı."""
    return await db.fetch(
        f"""
        SELECT c.{', c.'.join(_COLS.split(', '))},
               b.business_name, b.profile_photo, b.city,
               s.average_star, s.average_star_verified
          FROM campaigns c
          JOIN businesses b USING (business_id)
          JOIN business_stats s USING (business_id)
         WHERE now() BETWEEN c.starts_at AND c.expires_at
           AND ($2::text IS NULL OR b.city = $2)
           AND (NOT $3::boolean OR c.expires_at::date = CURRENT_DATE)
         ORDER BY c.created_at DESC
         LIMIT $1
        """,
        limit, city, bugun_biten,
    )


async def nearby(db: DB, lat: float, lng: float, radius_m: int, limit: int) -> list[asyncpg.Record]:
    """Yakınımdaki kampanyalar — cekilis_repo.nearby() ile birebir aynı desen:
    ST_DWithin filtreler (GIST index), ST_Distance mesafeyi ölçer.
    ST_MakePoint(lng, lat) — ÖNCE BOYLAM. Konumsuz işletmenin kampanyası listede yer almaz."""
    return await db.fetch(
        f"""
        SELECT c.{', c.'.join(_COLS.split(', '))},
               b.business_name, b.profile_photo, b.city,
               s.average_star, s.average_star_verified,
               ST_Distance(b.location, ST_MakePoint($2, $1)::geography) AS mesafe_m
          FROM campaigns c
          JOIN businesses b USING (business_id)
          JOIN business_stats s USING (business_id)
         WHERE now() BETWEEN c.starts_at AND c.expires_at
           AND b.location IS NOT NULL
           AND ST_DWithin(b.location, ST_MakePoint($2, $1)::geography, $3)
         ORDER BY mesafe_m
         LIMIT $4
        """,
        lat, lng, radius_m, limit,
    )


async def delete(db: DB, campaign_id: UUID, business_id: UUID) -> bool:
    """Kampanyayı kaldırır. business_id KOŞULU ŞART: yoksa bir işletme başkasının
    duyurusunu silebilirdi."""
    sonuc = await db.execute(
        "DELETE FROM campaigns WHERE campaign_id = $1 AND business_id = $2",
        campaign_id, business_id,
    )
    return sonuc.endswith("1")


async def followers_nearby(db: DB, business_id: UUID, radius_m: int, limit: int = 500) -> list[str]:
    """#13 + #35 — "yakınındaki işletme kampanya açtı" bildirimi için alıcı listesi.

    ⚠️ KİMİ SEÇİYORUZ: bu işletmeye DAHA ÖNCE oy vermiş ya da yorum yazmış kullanıcılar.
    "Yakındaki herkes" DEĞİL — kullanıcının konumunu sürekli takip etmiyoruz ve etmemeliyiz
    (konum yalnızca check-in anında, kullanıcının açık eylemiyle alınıyor).

    Yani buradaki "yakın", coğrafi değil İLGİSEL: daha önce bu işletmeyle etkileşmiş kişi.
    Bu hem gizlilik açısından dürüst hem de bildirimi alakalı kılıyor — rastgele bir
    reklamdan farkı bu."""
    rows = await db.fetch(
        """
        SELECT DISTINCT sender_id::text AS uid FROM (
            SELECT sender_id FROM business_stars    WHERE business_id = $1
            UNION
            SELECT sender_id FROM business_comments WHERE business_id = $1
        ) k
        LIMIT $2
        """,
        business_id, limit,
    )
    return [r["uid"] for r in rows]
