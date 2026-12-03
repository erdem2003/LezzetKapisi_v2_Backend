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

# #23 — "yerinde yazıldı" rozeti için yarıçap (metre). 150 m: bir binanın ve
# kaldırımının kapsandığı, GPS'in şehir içi hata payını (±20-50 m) tolere eden aralık.
#
# ⚠️ #46 ile bu artık yalnızca VARSAYILAN. Gerçek değer env'den gelir
# (CHECKIN_RADIUS_M) ve router tarafından parametre olarak geçirilir — yarıçap bir
# saha ayarıdır, şehir dokusuna göre değişir. Repository config'e bağlanmaz (bu
# depoda repository saf SQL'dir, ayar dışarıdan gelir).
VERIFY_RADIUS_M = 150

# #46-#48 — Kademeli güven. Bir oy/yorum satırının verification_level'ı:
#   0 = doğrulanmamış (puana SAYILMAZ)  ·  1 = konum  ·  2 = QR + konum
LEVEL_NONE, LEVEL_LOCATION, LEVEL_QR = 0, 1, 2

# ⚠️ İKİ AYRI SORU, İKİ AYRI SORGU — karıştırmak sessiz bir hataya yol açar:
#
#   (a) "Doğrulama ŞU AN geçerli mi?"  → bekleme dolmuş VE pencere bitmemiş
#       Yorum/oy yazılırken sorulur.
#   (b) "Bu kişinin burada AÇIK kaydı var mı?" → yalnızca pencere bitmemiş
#       Tekrar check-in'de sorulur (idempotentlik).
#
# Tek sorgu kullansaydık: kullanıcı check-in yapar, bekleme süresi (5 dk) dolmadan
# tekrar dokunur, (a) "aktif yok" der ve İKİNCİ BİR SATIR açılırdı — hem sayaç
# şişerdi hem bekleme süresi her dokunuşta sıfırlanıp freni işlevsiz bırakırdı.
# promosyon SÜTUNU (#51): bu check-in kupon kullanımıyla mı açıldı. Aktif ziyaret
# okunurken zaten geliyor; upsert_star/add_comment bunu OKUYUP kendi satırlarına yazar
# (aşağıda) — recompute_stats'in dışlayacağı damga buradan başlar.
_ACTIVE_CHECKIN_SQL = """
    SELECT check_in_id, level, created_at, usable_from, expires_at, promosyon
      FROM check_ins
     WHERE user_id = $1 AND business_id = $2
       AND now() >= usable_from AND now() < expires_at
     ORDER BY level DESC, expires_at DESC
     LIMIT 1
"""

_OPEN_CHECKIN_SQL = """
    SELECT check_in_id, level, created_at, usable_from, expires_at, promosyon
      FROM check_ins
     WHERE user_id = $1 AND business_id = $2
       AND now() < expires_at
     ORDER BY level DESC, expires_at DESC
     LIMIT 1
"""

# BusinessOut'un SABİT kısmı (location/geography HARİÇ — iç alan). Oynak sayaçlar business_stats'ta.
# #1 ile eklenenler (phone...amenities) da SABİT profildir: nadir değişir, profille
# birlikte okunur, birlikte cache'lenir. `open_now` BURADA YOK — o zamana bağlıdır ve
# cache'lenemez; router yanıtı üretirken opening_hours'tan hesaplar (bkz. saatler.py).
_COLS = """
    business_id, business_name, description, city, district, address,
    latitude, longitude, profile_photo, created_at,
    phone, website, price_level, opening_hours, amenities,
    messaging_enabled
"""

# --- open_now / price_level filtreleri (SQL parçaları) -----------------------
# Filtre SQL'de, gösterim Python'da: "şu an açık mı" bilgisini LİSTELERKEN elemek
# gerekiyor (LIMIT'ten önce), o yüzden bu koşul veritabanında çalışmak zorunda.
#
# Gün numarası: to_char(..., 'ID') → 1=Pazartesi ... 7=Pazar (opening_hours anahtarları).
# Saat dilimi Europe/Istanbul: sunucu UTC'de çalışsa da "açık mı" sorusunun cevabı
# işletmenin yerel saatine göredir.
#
# Gece yarısını aşan aralık (18:00–02:00): bitiş <= başlangıç ise koşul TERSİNE döner
# (now >= başlangıç VEYA now < bitiş).
_SIMDI = "(now() AT TIME ZONE 'Europe/Istanbul')"
_ACIK_MI = f"""
    EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
                 COALESCE(b.opening_hours -> to_char({_SIMDI}, 'ID'), '[]'::jsonb)
             ) AS aralik
        WHERE CASE
                WHEN (aralik ->> 1) <= (aralik ->> 0)
                    THEN to_char({_SIMDI}, 'HH24:MI') >= (aralik ->> 0)
                      OR to_char({_SIMDI}, 'HH24:MI') <  (aralik ->> 1)
                ELSE to_char({_SIMDI}, 'HH24:MI') >= (aralik ->> 0)
                 AND to_char({_SIMDI}, 'HH24:MI') <  (aralik ->> 1)
              END
    )
"""

# business_stats — OYNAK alanlar (router her istekte taze bindirir).
# #48 — doğrulanmış ikizler de buradan gelir; router eşiğe göre hangisini
# göstereceğine karar verir (_guven_bindir). Tek liste = tek okuma yolu.
_STAT_COLS = ("average_star, total_star, count_star, count_comments, count_clicks, labels, "
              "average_star_verified, total_star_verified, count_star_verified, "
              "count_comments_verified")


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
    phone: str | None = None,
    website: str | None = None,
    price_level: int | None = None,
    opening_hours: "str | None" = None,
    amenities: "list[str] | None" = None,
    messaging_enabled: bool = True,
) -> asyncpg.Record | None:
    """Kişiselleştirme: profil satırını + business_stats 1:1 boş satırını oluşturur (tek
    transaction). business_id (=sub) PK olduğu için zaten varsa ON CONFLICT DO NOTHING → None
    döner (çağıran 409 verir); o durumda stats satırı da açılmaz.

    #1 alanları (phone...amenities) OPSİYONEL: kayıt sırasında sorulmaz, işletme sonradan
    profilinden doldurur. opening_hours JSON METNİ olarak gelir (asyncpg jsonb'yi str bekler)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO businesses (
                    business_id, business_name, business_name_lower, description, city,
                    district, address, latitude, longitude, location, profile_photo,
                    phone, website, price_level, opening_hours, amenities
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9,
                    CASE WHEN $8::double precision IS NOT NULL AND $9::double precision IS NOT NULL
                         THEN ST_MakePoint($9, $8)::geography ELSE NULL END,
                    $10, $11, $12, $13, $14::jsonb, COALESCE($15::text[], '{{}}')
                )
                ON CONFLICT (business_id) DO NOTHING
                RETURNING {_COLS}
                """,
                business_id, business_name, business_name.lower(), description, city,
                district, address, latitude, longitude, profile_photo,
                phone, website, price_level, opening_hours, amenities,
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
    phone: str | None = None,
    website: str | None = None,
    price_level: int | None = None,
    opening_hours: "str | None" = None,
    amenities: "list[str] | None" = None,
    messaging_enabled: bool = True,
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
            profile_photo       = $10,
            phone               = $11,
            website             = $12,
            price_level         = $13,
            opening_hours       = $14::jsonb,
            amenities           = COALESCE($15::text[], '{{}}'),
            messaging_enabled   = $16
        WHERE business_id = $1
        RETURNING {_COLS}
        """,
        business_id, business_name, business_name.lower(), description, city,
        district, address, latitude, longitude, profile_photo,
        phone, website, price_level, opening_hours, amenities, messaging_enabled,
    )


async def upsert_star(db: DB, business_id: UUID, sender_id: UUID, star_value: float) -> int:
    """Kullanıcının bir işletmeye yıldızı — UNIQUE(sender_id, business_id) → tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron, idempotent).
    Kullanıcı 5→2'ye çevirirse ON CONFLICT aynı satırı günceller (yeni satır açılmaz) → sayım bozulmaz.

    #48 — Kademe: aktif check-in varsa oy DOĞRULANMIŞ sayılır ve ortalamaya girer.

    ⚠️ KADEME YAPIŞKAN (GREATEST): kullanıcı oy hakkını orada bulunarak kazandı; üç gün
    sonra 5'i 3'e çekmesi AYNI ZİYARETİN dürüst düzeltmesidir. Yapışkan olmasaydı
    işletmenin ortalaması, kullanıcı hiçbir şey yapmadan yalnızca takvim ilerlediği için
    değişirdi — bunu ne kullanıcıya ne jüriye açıklayabilirdik. Ayrıca "puanını
    düzeltirsen sesin kısılır" gibi ters bir teşvik doğardı.

    #51 — promosyon_ziyareti YAPIŞKAN DEĞİL (verification_level'ın aksine): bu oyun
    ŞU AN hangi ziyaretten geldiğini yansıtır. Kullanıcı üç hafta sonra GERÇEK bir
    ziyaretle oyunu güncellerse damga kalkar — cekilis.md §4.3 "taint kalıcı değil".

    Dönen: eklenen/güncellenen satırın nihai kademesi (mobil anında rozet gösterebilsin)."""
    row = await db.fetchrow(
        """
        WITH ci AS (
            SELECT check_in_id, level, promosyon FROM check_ins
             WHERE user_id = $1 AND business_id = $2
               AND now() >= usable_from AND now() < expires_at
             ORDER BY level DESC, expires_at DESC LIMIT 1
        )
        INSERT INTO business_stars
            (sender_id, business_id, star_value, verification_level, check_in_id,
             promosyon_ziyareti)
        SELECT $1, $2, $3,
               COALESCE((SELECT level FROM ci), 0),
               (SELECT check_in_id FROM ci),
               COALESCE((SELECT promosyon FROM ci), false)
        ON CONFLICT (sender_id, business_id) DO UPDATE SET
            star_value         = EXCLUDED.star_value,
            verification_level = GREATEST(business_stars.verification_level,
                                          EXCLUDED.verification_level),
            check_in_id        = COALESCE(business_stars.check_in_id, EXCLUDED.check_in_id),
            promosyon_ziyareti = EXCLUDED.promosyon_ziyareti,
            updated_at         = now()
        RETURNING verification_level
        """,
        sender_id, business_id, star_value,
    )
    return int(row["verification_level"])


# --- Yorumlar -----------------------------------------------------------------

_COMMENT_COLS = ("comment_id, sender_id, comment, created_at, reply, replied_at, "
                 "verified_at_location, verification_level, check_in_id, "
                 "photo_urls, edited_at")


async def add_comment(
    pool: asyncpg.Pool,
    business_id: UUID,
    sender_id: UUID,
    comment: str,
    lat: float | None = None,
    lng: float | None = None,
    radius_m: int = VERIFY_RADIUS_M,
    photo_urls: list[str] | None = None,
) -> asyncpg.Record:
    """Yorumu ekler + business_stats.count_comments'i 1 artırır (tek transaction). classified=false
    (varsayılan) → NLP Worker sonra labels'ı doldurur. Eklenen yorum satırını döner.

    #23 — "yerinde yazıldı": lat/lng verilmişse yorum, işletmenin yarıçapı içinden
    yazılıp yazılmadığı VERİTABANINDA hesaplanır (ST_DWithin). İstemcinin gönderdiği bir
    bayrağa güvenilmez; istemci ham konumu bildirir, kararı sunucu verir.

    #46 — İKİ YOL DA GEÇERLİ (VEYA ile birleşir):
      (a) aktif check-in varsa → onun kademesi (evden yazmayı mümkün kılan yol)
      (b) yazarken zaten yakındaysa → kademe 1
    (b) korunuyor çünkü aynı şeyi kanıtlıyor: kişi oradaydı. Yazarken oradaysan
    check-in'e gerek yok — ve #23'ün mevcut dört testi bozulmadan geçer.

    Konum da check-in de yoksa yorum YİNE yazılır, kademe 0 kalır (susturma yok)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                WITH ci AS (
                    SELECT check_in_id, level, promosyon FROM check_ins
                     WHERE user_id = $1 AND business_id = $2
                       AND now() >= usable_from AND now() < expires_at
                     ORDER BY level DESC, expires_at DESC LIMIT 1
                ), yakin AS (
                    SELECT COALESCE(
                        (SELECT ST_DWithin(b.location, ST_MakePoint($5, $4)::geography, $6)
                           FROM businesses b
                          WHERE b.business_id = $2
                            AND b.location IS NOT NULL
                            AND $4::double precision IS NOT NULL
                            AND $5::double precision IS NOT NULL),
                        false) AS ok
                )
                INSERT INTO business_comments
                    (sender_id, business_id, comment, check_in_id, verification_level,
                     verified_at_location, photo_urls, promosyon_ziyareti)
                SELECT $1, $2, $3,
                       (SELECT check_in_id FROM ci),
                       GREATEST(
                           COALESCE((SELECT level FROM ci), 0),
                           CASE WHEN (SELECT ok FROM yakin) THEN 1 ELSE 0 END
                       ),
                       (SELECT check_in_id FROM ci) IS NOT NULL OR (SELECT ok FROM yakin),
                       $7::text[],
                       COALESCE((SELECT promosyon FROM ci), false)
                RETURNING {_COMMENT_COLS}
                """,
                sender_id, business_id, comment, lat, lng, radius_m, photo_urls or [],
            )
            # count_comments artımlı (recompute ona dokunmaz); doğrulanmışı AYRICA sayarız
            # ki "40 yorumun 12'si doğrulanmış" diyebilelim.
            await conn.execute(
                """UPDATE business_stats
                      SET count_comments = count_comments + 1,
                          count_comments_verified = count_comments_verified
                              + CASE WHEN $2 > 0 THEN 1 ELSE 0 END
                    WHERE business_id = $1""",
                business_id, row["verification_level"],
            )
    return row


async def edit_comment(
    pool: asyncpg.Pool, comment_id: UUID, sender_id: UUID,
    comment: str, photo_urls: list[str] | None = None,
) -> asyncpg.Record | None:
    """#22 — Yorumu düzenler. YALNIZCA yazarı (sender_id koşulu SQL'de).

    ⚠️ `classified = false` YAPILIYOR: metin değişti, eski etiketler artık YANLIŞ.
    Router bunun ardından `stream:comment`'e yeniden iş bırakır → NLP Worker yeni
    metne göre etiketleri üretir. Mevcut idempotent akışın doğal kullanımı; yeni
    tablo, yeni worker, yeni kavram yok.

    labels da SIFIRLANIYOR: eski etiketler dursaydı, worker yeni etiketleri yazana
    kadar (saniyeler) kullanıcı ESKİ metnin etiketlerini YENİ metinle birlikte görürdü.

    Satır dönmezse: yorum yok ya da düzenleyen kişi yazarı değil (403'ü router verir).

    SAYAÇ (güvenlik denetimi 2026-09-25): eski etiketler business_stats.labels'tan AYNI
    transaction'da DÜŞÜLÜR. Eskiden düşülmüyordu; NLP yeni metni sınıflandırınca sayaç bir
    kez daha artıyordu. Yazar aynı yorumu tekrar tekrar düzenleyerek işletmenin herkese
    açık hijyen/şikâyet sayacını istediği kadar şişirebiliyordu.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            eski = await conn.fetchrow(
                "SELECT labels, classified FROM business_comments "
                "WHERE comment_id = $1 AND sender_id = $2 FOR UPDATE",
                comment_id, sender_id,
            )
            if eski is None:
                return None
            row = await conn.fetchrow(
                f"""
                UPDATE business_comments
                   SET comment    = $3,
                       photo_urls = COALESCE($4::text[], photo_urls),
                       edited_at  = now(),
                       classified = false,
                       labels     = NULL
                 WHERE comment_id = $1 AND sender_id = $2
                RETURNING {_COMMENT_COLS}, business_id
                """,
                comment_id, sender_id, comment, photo_urls,
            )
            if eski["classified"] and eski["labels"]:
                await _etiket_sayaclarini_kaydir(conn, row["business_id"], eski["labels"], -1)
            return row


# Yorum sıralaması — WHITELIST (değerler SQL'e gömülür; parametre DEĞİL → yalnızca bu
# sabit sözlükteki ifadeler kullanılabilir, enjeksiyon yüzeyi yok. _SEARCH_SORT deseni).
_COMMENT_SORT = {
    "new": "c.created_at DESC",                                   # varsayılan
    "helpful": "helpful_score DESC, c.created_at DESC",           # #2 — faydalılık oyu
    "trusted": "c.verified_at_location DESC, c.created_at DESC",  # #23 — yerinde yazılanlar önce
}


async def list_comments(
    db: DB,
    business_id: UUID,
    limit: int,
    offset: int,
    sort: str = "new",
    viewer_id: UUID | None = None,
    olumlu: bool = False,
) -> list[asyncpg.Record]:
    """Bir işletmenin GÖRÜNÜR yorumları + oy sayaçları (+ isteyenin kendi oyu).

    - olumlu=True: yalnız NLP'nin sınıflandırıp YALNIZ "genel_olumlu" (6) bulduğu yorumlar
      (ana sayfa "Herkesin konuştuğu yerler" balonu, 2026-12-01). Karışık yorum ("manzara
      güzel ama garson kaba") bilerek dışarıda: balonda şikâyet içeren bir alıntı çıkmasın.
      Etiketler yine dışarı VERİLMEZ; yalnız süzgeç olarak kullanılır.

    - status='removed' (moderasyon, #3) olanlar listeye GİRMEZ.
    - helpful_score / helpful_up / helpful_down alt sorgudan gelir; `viewer_id` verilirse
      `my_vote` de döner (mobil kalbi/oku dolu göstersin diye — my-star deseninin aynısı).
    - sort ∈ {new, helpful, trusted}; bilinmeyen → new.
    """
    order = _COMMENT_SORT.get(sort, _COMMENT_SORT["new"])
    return await db.fetch(
        f"""
        SELECT c.comment_id, c.sender_id, c.comment, c.created_at,
               c.reply, c.replied_at, c.verified_at_location,
               COALESCE(v.up, 0)   AS helpful_up,
               COALESCE(v.down, 0) AS helpful_down,
               COALESCE(v.score, 0) AS helpful_score,
               mv.vote AS my_vote
        FROM business_comments c
        LEFT JOIN LATERAL (
            SELECT count(*) FILTER (WHERE vote = 1)  AS up,
                   count(*) FILTER (WHERE vote = -1) AS down,
                   COALESCE(sum(vote), 0)            AS score
            FROM business_comment_votes bv WHERE bv.comment_id = c.comment_id
        ) v ON true
        LEFT JOIN business_comment_votes mv
               ON mv.comment_id = c.comment_id AND mv.voter_id = $4
        WHERE c.business_id = $1 AND c.status = 'visible'
          AND ($5::boolean IS FALSE OR (c.classified AND c.labels = ARRAY[6]))
        ORDER BY {order}
        LIMIT $2 OFFSET $3
        """,
        business_id, limit, offset, viewer_id, olumlu,
    )


# --- #2 · #3 · #12 — yorum etkileşimleri -------------------------------------

async def upsert_comment_vote(db: DB, comment_id: UUID, voter_id: UUID, vote: int) -> None:
    """Yararlılık oyu (+1 / -1). Kullanıcı başına tek oy → aynı yönde tekrar gelirse
    hiçbir şey değişmez, ters yönde gelirse GÜNCELLENİR (yıldızdaki upsert deseni)."""
    await db.execute(
        """
        INSERT INTO business_comment_votes (comment_id, voter_id, vote)
        VALUES ($1, $2, $3)
        ON CONFLICT (comment_id, voter_id) DO UPDATE SET vote = EXCLUDED.vote
        """,
        comment_id, voter_id, vote,
    )


async def delete_comment_vote(db: DB, comment_id: UUID, voter_id: UUID) -> None:
    """Oyu geri çeker. Kayıt yoksa da hata yok (idempotent 204)."""
    await db.execute(
        "DELETE FROM business_comment_votes WHERE comment_id = $1 AND voter_id = $2",
        comment_id, voter_id,
    )


async def add_report(db: DB, comment_id: UUID, reporter_id: UUID, reason: str) -> bool:
    """Yorumu bildirir. Aynı kullanıcı aynı yorumu ikinci kez bildirirse False döner
    (UNIQUE → DO NOTHING): sayaç şişirilemez, ama istemciye hata da verilmez (idempotent)."""
    row = await db.fetchrow(
        """
        INSERT INTO business_comment_reports (comment_id, reporter_id, reason)
        VALUES ($1, $2, $3)
        ON CONFLICT (comment_id, reporter_id) DO NOTHING
        RETURNING report_id
        """,
        comment_id, reporter_id, reason,
    )
    return row is not None


async def list_reports(db: DB, status: str, limit: int, offset: int) -> list[asyncpg.Record]:
    """Moderasyon kuyruğu (internal): bildirimler + bildirilen yorumun metni.

    Ayrı bir moderasyon SERVİSİ açılmadı — bir sütun + bir internal liste ucu yeterli."""
    return await db.fetch(
        """
        SELECT r.report_id, r.comment_id, r.reporter_id, r.reason, r.status, r.created_at,
               c.business_id, c.sender_id, c.comment, c.status AS comment_status,
               b.business_name
        FROM business_comment_reports r
        JOIN business_comments c USING (comment_id)
        LEFT JOIN businesses b ON b.business_id = c.business_id   -- aynı DB; moderatör UUID değil ad görsün
        WHERE r.status = $1
        ORDER BY r.created_at
        LIMIT $2 OFFSET $3
        """,
        status, limit, offset,
    )


async def resolve_report(pool: asyncpg.Pool, report_id: UUID, karar: str) -> bool:
    """Moderasyon kararı (internal). karar='removed' → yorum da gizlenir ve
    count_comments düşürülür; karar='reviewed' → yorum kalır, bildirim kapanır.

    Yorumu SİLMİYORUZ, gizliyoruz: silmek etiket sayaçlarını (labels) geriye dönük bozar."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE business_comment_reports SET status = $2
                WHERE report_id = $1 AND status = 'pending'
                RETURNING comment_id
                """,
                report_id, karar,
            )
            if row is None:
                return False                      # yok ya da zaten karara bağlanmış (idempotent)
            if karar != "removed":
                return True

            gizlenen = await conn.fetchrow(
                """
                UPDATE business_comments SET status = 'removed'
                WHERE comment_id = $1 AND status = 'visible'
                RETURNING business_id
                """,
                row["comment_id"],
            )
            if gizlenen is not None:
                await conn.execute(
                    "UPDATE business_stats SET count_comments = GREATEST(count_comments - 1, 0)"
                    " WHERE business_id = $1",
                    gizlenen["business_id"],
                )
    return True


async def set_reply(db: DB, comment_id: UUID, reply: str | None) -> asyncpg.Record | None:
    """#12 — işletmenin yoruma cevabı. reply=None → cevabı kaldırır.
    Sahiplik kontrolü ÇAĞIRANDA (yorumun business_id'si token sub'a eşit mi)."""
    return await db.fetchrow(
        f"""
        UPDATE business_comments
        SET reply = $2, replied_at = CASE WHEN $2::text IS NULL THEN NULL ELSE now() END
        WHERE comment_id = $1
        RETURNING {_COMMENT_COLS}
        """,
        comment_id, reply,
    )


async def get_comment(db: DB, comment_id: UUID) -> asyncpg.Record | None:
    """Tek yorum (sahiplik kontrolü için sender_id + business_id ile). Yoksa None."""
    return await db.fetchrow(
        "SELECT comment_id, sender_id, business_id FROM business_comments WHERE comment_id = $1",
        comment_id,
    )


async def delete_comment(pool: asyncpg.Pool, comment_id: UUID, business_id: UUID) -> None:
    """Yorumu siler; sayaçları YALNIZ satır gerçekten silindiyse düşer (tek transaction).

    `RETURNING` (denetim 2026-09-25): eskiden DELETE 0 satır etkilese bile sayaç düşüyordu;
    aynı yoruma eşzamanlı iki silme isteği count_comments'i iki kez azaltıyordu. Etiket
    sayaçları da artık düşülüyor (sınıflandırılmış yorum silinince etiketi kalmasın)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            silinen = await conn.fetchrow(
                "DELETE FROM business_comments WHERE comment_id = $1 RETURNING labels, classified",
                comment_id,
            )
            if silinen is None:
                return
            await conn.execute(
                "UPDATE business_stats SET count_comments = GREATEST(count_comments - 1, 0) WHERE business_id = $1",
                business_id,
            )
            if silinen["classified"] and silinen["labels"]:
                await _etiket_sayaclarini_kaydir(conn, business_id, silinen["labels"], -1)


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
            # ATOMİK artış (denetim 2026-09-25): eskiden oku → Python'da topla → yaz idi;
            # iki NLP tüketicisi aynı işletmenin iki yorumunu aynı anda işlerse biri
            # diğerinin artışını eziyordu. Şimdi artış SQL'de, satır kilidiyle.
            await _etiket_sayaclarini_kaydir(conn, row["business_id"], labels, +1)
    return True


async def _etiket_sayaclarini_kaydir(conn, business_id: UUID, labels: list[int], yon: int) -> None:
    """business_stats.labels[8] sayaçlarını `yon` (+1/-1) kadar kaydırır; 0'ın altına inmez.
    Aynı etiket listede birden çok kez geçerse o kadar sayılır (classify ile simetrik)."""
    fark = [0] * 8
    for idx in labels:
        if 0 <= idx < 8:
            fark[idx] += yon
    await conn.execute(
        """
        UPDATE business_stats
           SET labels = ARRAY(
                   SELECT GREATEST(COALESCE(labels[i], 0) + ($2::int[])[i], 0)
                     FROM generate_series(1, 8) AS i ORDER BY i),
               updated_at = now()
         WHERE business_id = $1
        """,
        business_id, fark,
    )


async def get_user_star(db: DB, business_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU işletmeye verdiği yıldız (varsa). Yoksa None (henüz oy vermemiş).
    Mobil, işletme sayfasını açınca 'önceki oyunu dolu göstermek' için çağırır."""
    row = await db.fetchrow(
        "SELECT star_value FROM business_stars WHERE business_id = $1 AND sender_id = $2",
        business_id, sender_id,
    )
    return row["star_value"] if row is not None else None


# --- Check-in (ziyaret doğrulaması) ------------------------------------------
# #46 — "Buradayım" kaydı. Bir check-in, 24 saat boyunca o işletmeye ait
# değerlendirmeleri (işletme yıldızı + yorumu + N menü öğesi) DOĞRULANMIŞ yapar.
# Amaç: kişi evde akşam yazsa bile ziyaret şartı korunsun — kimse susturulmadan.


async def active_check_in(db: DB, business_id: UUID, user_id: UUID) -> asyncpg.Record | None:
    """Kullanıcının bu işletmede aktif check-in'i (yoksa None). idx_check_ins_active kullanır.

    Aynı anda birden çok aktif kayıt olabilir (QR'sız sonra QR'lı); `level DESC` ile
    EN GÜÇLÜ olan seçilir — kullanıcı kazandığı en iyi kanıtı kaybetmemeli."""
    return await db.fetchrow(_ACTIVE_CHECKIN_SQL, user_id, business_id)


async def open_check_in(db: DB, business_id: UUID, user_id: UUID) -> asyncpg.Record | None:
    """Süresi dolmamış check-in (bekleme süresi dolmamış olsa BİLE).

    Yalnızca TEKRAR check-in'de kullanılır: aktif olmasa da açık bir kayıt varken
    yenisini açmak, bekleme süresini her dokunuşta sıfırlamak demek olurdu."""
    return await db.fetchrow(_OPEN_CHECKIN_SQL, user_id, business_id)


async def measure_distance(db: DB, business_id: UUID, lat: float, lng: float) -> float | None:
    """İşletmeye METRE cinsinden gerçek mesafe; işletme yoksa ya da konumu yoksa None.

    Mesafeyi SUNUCU ölçer — istemcinin "yakınım" iddiası hiçbir yerde kabul edilmez.
    ST_MakePoint(lng, lat): PostGIS'te ÖNCE BOYLAM (bu depoda tekrarlanan bir tuzak)."""
    row = await db.fetchrow(
        """
        SELECT ST_Distance(location, ST_MakePoint($2, $1)::geography) AS m
          FROM businesses
         WHERE business_id = $3 AND location IS NOT NULL
        """,
        lat, lng, business_id,
    )
    return None if row is None else float(row["m"])


async def create_check_in(
    db: DB, business_id: UUID, user_id: UUID, *,
    level: int, lat: float, lng: float, distance_m: float, accuracy_m: float | None,
    window_hours: int, dwell_minutes: int, promosyon: bool = False,
) -> asyncpg.Record:
    """Yeni check-in satırı açar. Pencere sınırları SATIRDA dondurulur (migration notu).

    Çağırmadan önce `active_check_in` ile bakılır: aktif kayıt varken YENİ SATIR AÇILMAZ
    (bkz. ensure_check_in). Burada kısıt yok çünkü kullanıcı gelecek hafta gerçekten
    tekrar gelebilir — UNIQUE(user_id, business_id) onu sonsuza dek engellerdi.

    #51 — promosyon=True: bu check-in bir çekiliş kuponunun okutulmasıyla açıldı.
    O PENCEREDE yazılan puan/yorum recompute_stats tarafından ortalamadan dışlanır
    (aynı fonksiyon, aynı check-in mantığı — kupon kullanımı check-in'i TEKRAR YAZMAZ)."""
    return await db.fetchrow(
        """
        INSERT INTO check_ins
            (user_id, business_id, level, latitude, longitude, distance_m, accuracy_m,
             usable_from, expires_at, promosyon)
        VALUES ($1, $2, $3, $4, $5, $6, $7,
                now() + make_interval(mins => $8),
                now() + make_interval(hours => $9), $10)
        RETURNING check_in_id, level, created_at, usable_from, expires_at, distance_m, promosyon
        """,
        user_id, business_id, level, lat, lng, distance_m, accuracy_m,
        dwell_minutes, window_hours, promosyon,
    )


async def count_check_ins(db: DB, business_id: UUID, days: int) -> int:
    """Son `days` gün içindeki check-in sayısı — işletme paneli (#12) için."""
    row = await db.fetchrow(
        """SELECT count(*) AS n FROM check_ins
            WHERE business_id = $1 AND created_at >= now() - make_interval(days => $2)""",
        business_id, days,
    )
    return int(row["n"]) if row else 0


async def aktif_checkin_sayisi(db: DB, business_id: UUID) -> int:
    """#60 — 'şu an X kişi burada': süresi henüz dolmamış check-in sayısı.

    `count_check_ins`den farkı: gün penceresi değil, `expires_at > now()` — yalnızca
    ŞU AN geçerli olanlar. Aynı kullanıcının aynı işletmede üst üste açtığı birden
    çok aktif satır (QR'sız sonra QR'lı, bkz. active_check_in) burada AYRI sayılır;
    kaba bir yoğunluk sinyali için bu kabul edilebilir (kesin kişi sayısı değil)."""
    row = await db.fetchrow(
        "SELECT count(*) AS n FROM check_ins WHERE business_id = $1 AND expires_at > now()",
        business_id,
    )
    return int(row["n"]) if row else 0


async def delete_user_check_ins(db: DB, user_id: UUID) -> int:
    """KVKK — hesap silinince kullanıcının BAŞKA işletmelere yaptığı check-in'ler de gider.
    (Kendi işletmesininkiler business silinirken CASCADE ile zaten gidiyor.)
    Bu satır atlanırsa kişisel konum geçmişi sistemde kalır — atlanmamalı."""
    sonuc = await db.execute("DELETE FROM check_ins WHERE user_id = $1", user_id)
    return int(sonuc.split()[-1]) if sonuc else 0


async def user_activity(db: DB, user_id: UUID) -> dict:
    """#34 — Kullanicinin ISLETME tarafindaki etkinligi.

    NEDEN BURADA HESAPLANIYOR: business_stars/business_comments business_db'de.
    User Service bu tablolari GOREMEZ (database-per-service) — internal HTTP ile
    sorar. "Her servis kendi verisini sayar" kurali.

    Tek sorguda uc sayac: ayri sorgular uc gidis-donus demekti ve hicbiri digerine
    bagimli degil."""
    row = await db.fetchrow(
        """
        SELECT
            (SELECT count(*) FROM business_comments WHERE sender_id = $1)            AS yorum,
            (SELECT count(*) FROM business_stars    WHERE sender_id = $1)            AS oy,
            (SELECT round(avg(star_value)::numeric, 2) FROM business_stars
              WHERE sender_id = $1)                                                  AS ort_oy,
            -- "Gezgin" rozeti icin: kac FARKLI ilcede degerlendirme yapmis
            (SELECT count(DISTINCT b.district)
               FROM business_stars s JOIN businesses b USING (business_id)
              WHERE s.sender_id = $1 AND b.district IS NOT NULL)                     AS ilce,
            -- Dogrulanmis katki: guven ozelliginin kullanici tarafindaki karsiligi
            (SELECT count(*) FROM business_stars
              WHERE sender_id = $1 AND verification_level > 0)                       AS dogrulanmis_oy
        """,
        user_id,
    )
    return {
        "yorum": int(row["yorum"]),
        "oy": int(row["oy"]),
        "ortalama_verilen_puan": float(row["ort_oy"]) if row["ort_oy"] is not None else None,
        "farkli_ilce": int(row["ilce"]),
        "dogrulanmis_oy": int(row["dogrulanmis_oy"]),
    }


async def recompute_stats(db: DB, business_id: UUID) -> None:
    """business_stats'taki YILDIZ sayaçlarını KAYNAK tablodan (business_stars) YENİDEN hesaplar —
    idempotent (baştan üretir; artımlı DEĞİL → 5→2 oy değişimi doğru yansır). Rating Worker'ın
    internal ucundan çağrılır.

    YALNIZCA yıldız alanlarına dokunur (count_star/total_star/average_star + _verified ikizleri);
    count_comments/labels NLP Worker'ın/uygulama mantığının alanıdır, count_clicks detay
    görüntülemede artar → ELLENMEZ.

    #48 — İKİ TAKIM SAYAÇ tek taramada üretilir (FILTER). average_star'ın ANLAMI
    DEĞİŞMEZ (tüm oylar): üstüne yazsaydık chatbot RAG'i, curated `top_rated` rafı ve
    #12 paneli sessizce başka bir sayı okumaya başlardı. Hangisinin GÖSTERİLECEĞİNE
    router karar verir (eşik kuralı). FILTER yalnız bir toplama koşuludur → recompute
    tamamen idempotent kalır.

    #51 — `WHERE NOT promosyon_ziyareti` KAYNAK SORGUYA girer, FILTER'a değil: bu satır
    HİÇBİR ortalamaya katılmasın istiyoruz (ham VE doğrulanmış), tek bir koşula sayaçları
    ELE VERMEK (chatbot RAG'i, top_rated, panel) yeter — bkz. cekilis.md §4.2."""
    await db.execute(
        """
        UPDATE business_stats bs SET
            count_star            = s.cnt,
            total_star            = s.tot,
            average_star          = CASE WHEN s.cnt   > 0 THEN s.tot   / s.cnt   ELSE 0 END,
            count_star_verified   = s.cnt_v,
            total_star_verified   = s.tot_v,
            average_star_verified = CASE WHEN s.cnt_v > 0 THEN s.tot_v / s.cnt_v ELSE 0 END,
            updated_at            = now()
        FROM (SELECT count(*)                                                    AS cnt,
                     COALESCE(sum(star_value), 0)                                AS tot,
                     count(*) FILTER (WHERE verification_level > 0)              AS cnt_v,
                     COALESCE(sum(star_value) FILTER (WHERE verification_level > 0), 0) AS tot_v
                FROM business_stars
               WHERE business_id = $1 AND NOT promosyon_ziyareti) s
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
    *, open_now: bool = False, price_level: int | None = None,
) -> list[asyncpg.Record]:
    """Verilen (lat,lng) merkezinin radius_m METRE yarıçapındaki işletmeler, EN YAKIN önce.
    SABİT profil + mesafe_m döner; oynak sayaçlar router'da bindirilir.

    PostGIS:
      - ST_MakePoint(lng, lat)::geography  → aranan merkez nokta (DİKKAT: önce boylam, sonra enlem).
      - ST_DWithin(location, merkez, r)     → GIST index'i kullanır; r metre içindekileri FİLTRELER.
      - ST_Distance(location, merkez)       → gerçek küresel mesafe (metre) → sıralama + mesafe_m.
    location NULL olan (konumsuz) işletmeler dışta kalır.

    #1 filtreleri: open_now → yalnızca ŞU AN açık olanlar; price_level → fiyat segmenti.
    İkisi de SQL'de uygulanır (LIMIT'ten ÖNCE elenmeleri gerekir).
    """
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS},
               ST_Distance(b.location, ST_MakePoint($2, $1)::geography) AS mesafe_m
        FROM businesses b
        WHERE b.location IS NOT NULL
          AND ST_DWithin(b.location, ST_MakePoint($2, $1)::geography, $3)
          AND (NOT $5::boolean OR {_ACIK_MI})
          AND ($6::smallint IS NULL OR b.price_level = $6)
        ORDER BY mesafe_m
        LIMIT $4
        """,
        lat, lng, radius_m, limit, open_now, price_level,
    )


async def ids_nearby(db: DB, lat: float, lng: float, radius_m: int, limit: int = 200) -> list[UUID]:
    """Yarıçap içindeki işletme id'leri (en yakın önce) — #17 için internal uç.

    Menü servisi "yakınımdaki X kategorisindeki yemekler" sorusunu yanıtlarken çağırır:
    konum business_db'de, kategori menu_db'de → CROSS-DB JOIN YOK, id listesi taşınır
    (curated'daki `internal/business-ids` deseninin konumlu ikizi)."""
    rows = await db.fetch(
        """
        SELECT business_id
        FROM businesses
        WHERE location IS NOT NULL
          AND ST_DWithin(location, ST_MakePoint($2, $1)::geography, $3)
        ORDER BY ST_Distance(location, ST_MakePoint($2, $1)::geography)
        LIMIT $4
        """,
        lat, lng, radius_m, limit,
    )
    return [r["business_id"] for r in rows]


async def by_ids(db: DB, business_ids: list[UUID]) -> list[asyncpg.Record]:
    """Toplu okuma (#5'in N+1 çözümü): id listesiyle SABİT profilleri tek sorguda getirir.

    Favori listesi yalnızca target_id döndürüyor; mobil 20 favori için 20 istek atmasın
    diye tek `= ANY($1)` sorgusu. Bulunamayan id sessizce dönmez (silinmiş hedef)."""
    if not business_ids:
        return []
    return await db.fetch(
        f"SELECT {_COLS} FROM businesses WHERE business_id = ANY($1::uuid[])",
        business_ids,
    )


# --- Curated (ana sayfa rafları) ---------------------------------------------
# Ana sayfadaki "Keşfet" rafları. SABİT profil kolonları (b. önekli, _COLS ile aynı) döner;
# oynak sayaçlar router'da _attach_stats ile TAZE bindirilir (liste uçlarının aynı deseni).
# city None → "Tümü" (il filtresi yok). MIN_RATED: tek 5 yıldızın listeyi ele geçirmesini önler
# (dev verisi az → 1; ölçekte 3-5 yapılabilir).
_CURATED_COLS = (
    "b.business_id, b.business_name, b.description, b.city, b.district, b.address, "
    "b.latitude, b.longitude, b.profile_photo, b.created_at, "
    "b.phone, b.website, b.price_level, b.opening_hours, b.amenities"
)
MIN_RATED = 1
BAYES_SANAL_OY = 5   # top_rated sıralamasında ortalamaya eklenen sanal oy sayısı
# Sanal oyların değeri. Veriden (genel ortalama) alınmıyor: az işletmeli/yeni bir veritabanında
# ortalama 5'e yakın çıkıp tek oylu işletmeyi yine öne geçirebiliyordu (test bunu yakaladı).
BAYES_ONSEL = 3.5


async def curated(db: DB, kind: str, city: str | None, limit: int) -> list[asyncpg.Record]:
    """Ana sayfa rafı. kind:
       - top_rated       → en yüksek ortalama yıldız (en az MIN_RATED oy).
       - most_commented  → en çok yorumlanan (>0).
       - rising          → SON 7 GÜNDE en çok yeni oy+yorum alan (gerçek 'yükseliş'; 0 aktivite düşer).
       - newest          → en son eklenen işletmeler; puan/yorum ŞARTI YOK. Henüz değerlendirme
                           almamış bir şehirde Keşfet boş kalmasın diye (telefon testi 2026-12-03, Bartın).
    Bilinmeyen kind → boş liste."""
    if kind == "newest":
        return await db.fetch(
            f"""
            SELECT {_CURATED_COLS}
            FROM businesses b JOIN business_stats s USING (business_id)
            WHERE ($1::text IS NULL OR b.city = $1)
            ORDER BY b.created_at DESC
            LIMIT $2
            """,
            city, limit,
        )
    if kind == "top_rated":
        return await db.fetch(
            f"""
            SELECT {_CURATED_COLS}
            FROM businesses b JOIN business_stats s USING (business_id)
            WHERE ($1::text IS NULL OR b.city = $1) AND s.count_star >= {MIN_RATED}
            -- Bayes ortalaması: puan, genel ortalamaya BAYES_SANAL_OY kadar sanal oyla çekilir.
            -- Düz ortalamada tek bir 5★ oy 17 oyla 4,3 alan işletmeyi geçiyordu (telefon testi).
            ORDER BY (s.average_star * s.count_star + {BAYES_SANAL_OY} * {BAYES_ONSEL})
                     / (s.count_star + {BAYES_SANAL_OY}) DESC,
                     s.count_star DESC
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


async def ids_by_city(db: DB, city: str, district: str | None = None) -> list[UUID]:
    """Bir ildeki (ve istenirse ilçedeki) işletme id'leri — menü servisinin aggregator'ı
    (şehir→id'ler→menü) için internal uçtan çağrılır. Boş il → boş liste.

    district: #24'ün bölgesel fiyat endeksi ilçe kırılımı istiyor ("Çankaya'da Adana dürüm
    ortalaması"). İlçe business_db'de, fiyat menu_db'de → id listesi taşınır, join yapılmaz."""
    rows = await db.fetch(
        """
        SELECT business_id FROM businesses
        WHERE city = $1 AND ($2::text IS NULL OR district = $2)
        """,
        city, district,
    )
    return [r["business_id"] for r in rows]


# --- İÇ UÇ (chatbot) — mimari denetim -----------------------------------------
# chatbot_ro rolüyle business_db'ye DOĞRUDAN bağlanan services/chatbot/repository/
# business_repo.py'nin list_businesses/find_by_names/by_ids fonksiyonlarının SQL
# deseni buraya taşındı (birebir aynı filtre mantığı); chatbot artık bu ucu HTTP
# ile çağıracak (database-per-service ihlali kapatılıyor). curated()/search_by_name()
# ile AYNI desen: JOIN yalnız FİLTRELEME/SIRALAMA için — oynak sayaçlar router'da
# _attach_stats ile TAZE bindirilir, burada bayat JOIN sonucu döndürülmez.
_INTERNAL_SORT = {
    "puan":     "s.average_star DESC NULLS LAST",
    "oy":       "s.count_star DESC NULLS LAST",       # en çok OY alan (ortalamadan farklı)
    "yorum":    "s.count_comments DESC NULLS LAST",
    "yeni":     "b.created_at DESC",
    "rastgele": "random()",
    "ad":       "b.business_name_lower ASC",
}


async def internal_filter(
    db: DB,
    *,
    siralama: str = "puan",
    limit: int = 5,
    city: "str | None" = None,
    district: "str | None" = None,
    ids: "list[UUID] | None" = None,
    names: "list[str] | None" = None,
    text: "str | None" = None,
    min_votes: int = 0,
) -> list[asyncpg.Record]:
    """İÇ UÇ — chatbot'un işletme tool'ları için tek, esnek filtre sorgusu.

    ids VE names AYRI parametre ama TEK sorguda birleşir: chatbot LLM'i birden çok
    işletmeyi karşılaştırırken tek çağrıda hepsini alsın diye (N+1'e düşmesin).
    names eşleşmesi business_name_lower ÜZERİNDEN (index'li) tam eşleşme arar —
    chatbot repo'sundaki find_by_names ile birebir aynı davranış.

    min_votes YALNIZCA siralama='puan' iken uygulanır — chatbot repo'sundaki orijinal
    davranış korundu: "en güvenilir puanlılar" sorusu min_votes ister, diğer
    sıralamalarda (yeni/rastgele/ad) bu eşiğin bir anlamı yok."""
    args: list = []

    def bagla(deger) -> str:
        args.append(deger)
        return f"${len(args)}"

    kosullar: list[str] = []
    if city:
        kosullar.append(f"b.city = {bagla(city)}")
    if district:
        kosullar.append(f"b.district ILIKE {bagla(district.strip())}")
    if ids:
        kosullar.append(f"b.business_id = ANY({bagla(ids)}::uuid[])")
    if names:
        kucuk = [n.strip().lower() for n in names if n and n.strip()]
        if kucuk:
            kosullar.append(f"b.business_name_lower = ANY({bagla(kucuk)}::text[])")
    if text:
        kosullar.append(f"b.business_name_lower ILIKE {bagla(f'%{text.strip().lower()}%')}")
    if siralama == "puan" and min_votes:
        kosullar.append(f"COALESCE(s.count_star, 0) >= {bagla(min_votes)}")

    where = f"WHERE {' AND '.join(kosullar)}" if kosullar else ""
    sql = (
        f"SELECT {_CURATED_COLS} FROM businesses b "
        f"LEFT JOIN business_stats s USING (business_id) "
        f"{where} "
        f"ORDER BY {_INTERNAL_SORT.get(siralama, _INTERNAL_SORT['puan'])} "
        f"LIMIT {bagla(limit)}"
    )
    return await db.fetch(sql, *args)


# Arama sıralaması — kullanıcı çipten seçer. Değerler WHITELIST (SQL'e gömülür; parametre DEĞİL,
# o yüzden enjeksiyon yok — yalnızca bu sabit sözlükteki ifadeler kullanılır).
_SEARCH_SORT = {
    "name": "b.business_name_lower",                       # varsayılan (alfabetik)
    "rating": "s.average_star DESC, s.count_star DESC",    # puana göre
    "comments": "s.count_comments DESC",                  # yoruma göre
    # #48 — doğrulanmış puana göre: yalnızca ziyareti kanıtlanmış oylardan hesaplanan
    # ortalama. Eşik (count_star_verified) burada da geçerli: 1 doğrulanmış 5 yıldız
    # listeyi ele geçirmesin.
    "verified": "s.average_star_verified DESC, s.count_star_verified DESC",
}

# #16 — SIRALAMA ŞEFFAFLIĞI. Rakiplerin hiçbirinde yok: kullanıcı listeyi neye göre
# gördüğünü ve HANGİ EŞİĞİN uygulandığını bilmiyor.
#
# Metin BACKEND'DE duruyor, mobilde değil: sıralama kuralı burada tanımlı, açıklaması
# da burada olmalı. Ayrı yerlerde dursaydı biri değişip diğeri kalır ve arayüz
# kullanıcıya YANLIŞ bir kural anlatırdı — şeffaflık özelliğinin kendisi yalan söylerdi.
_SORT_ACIKLAMA = {
    "name": "Alfabetik sıralı",
    "rating": f"Puana göre sıralı (en az {MIN_RATED} oy)",
    "comments": "Yorum sayısına göre sıralı",
    "verified": f"Doğrulanmış puana göre sıralı (en az {MIN_RATED} doğrulanmış oy)",
    "distance": "En yakından uzağa sıralı",
    "price_performance": "Fiyat/performansa göre sıralı",
}


def sort_aciklama(sort: str) -> str:
    """Kullanıcıya gösterilecek "neye göre sıralı" etiketi."""
    return _SORT_ACIKLAMA.get(sort, _SORT_ACIKLAMA["name"])


async def search_by_name(
    db: DB, q: str, limit: int, offset: int, city: str | None = None, sort: str = "name",
    *, open_now: bool = False, price_level: int | None = None,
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
          AND (NOT $5::boolean OR {_ACIK_MI})
          AND ($6::smallint IS NULL OR b.price_level = $6)
        ORDER BY {order}
        LIMIT $2 OFFSET $3
        """,
        q, limit, offset, city, open_now, price_level,
    )


# --- #12 — İşletme paneli: istatistik ----------------------------------------
# YENİ TABLO YOK: sayısal veri business_stats'ta, zaman bilgisi business_stars ve
# business_comments'in created_at sütunlarında zaten duruyor. Panel bunları OKUR.
#
# ⚠️ Mikroservis sınırı: işletmenin YEMEK istatistikleri menu_db'de. Business servisi
# oraya join ATAMAZ; mobil iki ucu ayrı çağırıp birleştirir (bkz. faz1.md #12).

async def star_histogram(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    """1–5 yıldız dağılımı. Ortalamadan çok daha bilgilendirici: 4.0 ortalama,
    "herkes 4 verdi" ile "yarısı 5 yarısı 3 verdi"yi ayırt etmez.

    star_value DOUBLE (0–5) olduğu için tam sayıya yuvarlanır; 0 verilen oylar 1'e
    değil kendi kovasına (0) düşer."""
    return await db.fetch(
        """
        SELECT round(star_value)::int AS yildiz, count(*) AS adet
        FROM business_stars
        WHERE business_id = $1
        GROUP BY 1 ORDER BY 1
        """,
        business_id,
    )


async def activity_timeseries(db: DB, business_id: UUID, days: int) -> list[asyncpg.Record]:
    """Günlük zaman serisi: o gün kaç yıldız, kaç yorum geldi + günün ortalama yıldızı.

    İki kaynak (stars + comments) FULL OUTER JOIN ile birleşir: yalnızca yorum gelen
    ya da yalnızca oy gelen günler de seride yer alır (biri boşsa 0 döner)."""
    return await db.fetch(
        """
        SELECT COALESCE(s.gun, c.gun) AS gun,
               COALESCE(s.adet, 0)    AS yildiz_adet,
               COALESCE(s.ortalama, 0) AS yildiz_ortalama,
               COALESCE(c.adet, 0)    AS yorum_adet
        FROM (
            SELECT date_trunc('day', created_at)::date AS gun,
                   count(*) AS adet, avg(star_value) AS ortalama
            FROM business_stars
            WHERE business_id = $1 AND created_at > now() - make_interval(days => $2)
            GROUP BY 1
        ) s
        FULL OUTER JOIN (
            SELECT date_trunc('day', created_at)::date AS gun, count(*) AS adet
            FROM business_comments
            WHERE business_id = $1 AND created_at > now() - make_interval(days => $2)
              AND status = 'visible'
            GROUP BY 1
        ) c ON s.gun = c.gun
        ORDER BY 1
        """,
        business_id, days,
    )


async def window_summary(db: DB, business_id: UUID, days: int) -> asyncpg.Record:
    """Seçilen pencerenin (son `days` gün) özeti: oy sayısı + ortalaması, görünür yorum sayısı.

    business_stats sayaçları TÜM ZAMANLARIN toplamıdır; panelin "son 24 saat" kartı ve
    istatistik ekranının 7/30/90 gün seçimi bu pencere değerlerini gösterir. Görüntülenme
    burada YOK: count_clicks zaman damgası taşımıyor (business_view_stats yalnız gün/saat
    kovası tutar, tarih değil), o yüzden pencereye bölünemez."""
    return await db.fetchrow(
        """
        SELECT
            (SELECT count(*) FROM business_stars
              WHERE business_id = $1 AND created_at > now() - make_interval(days => $2)) AS star_count,
            (SELECT avg(star_value) FROM business_stars
              WHERE business_id = $1 AND created_at > now() - make_interval(days => $2)) AS star_avg,
            (SELECT count(*) FROM business_comments
              WHERE business_id = $1 AND created_at > now() - make_interval(days => $2)
                AND status = 'visible') AS comment_count
        """,
        business_id, days,
    )


async def unanswered_comments(db: DB, business_id: UUID) -> int:
    """Cevaplanmamış yorum sayısı (#12 panelinin "yapılacak" göstergesi)."""
    return await db.fetchval(
        """
        SELECT count(*) FROM business_comments
        WHERE business_id = $1 AND status = 'visible' AND reply IS NULL
        """,
        business_id,
    ) or 0


# --- #27 — Etiket trendi ve erken uyarı --------------------------------------
# Veri ZATEN hazır: business_comments.labels satır bazında, created_at yanında.
# Rakipler bunu yapamıyor çünkü etiket sayacı yok — fark özellikte değil VERİ MODELİNDE.

# labels[8] indeksleri (v1'den taşındı; sıralama SABİTTİR, değiştirilemez).
LABEL_ADLARI = (
    "hijyen", "kurye", "kotu_lezzet", "porsiyon",
    "eksik_urun", "fiyat_problemi", "genel_olumlu", "belirsiz",
)


async def label_trend(db: DB, business_id: UUID, weeks: int) -> list[asyncpg.Record]:
    """Son `weeks` haftanın HAFTALIK etiket sayıları (8 etiketin her biri ayrı sütun).

    `0 = ANY(labels)` → o yorumda 'hijyen' etiketi var mı. Postgres dizi araması;
    labels küçük (en fazla 8 eleman) olduğu için index'e gerek yok.

    classified=false yorumlar SAYILMAZ: henüz BERT'ten geçmemiş bir yorumun etiketi
    yok, "etiket gelmedi" ile "etiket çıkmadı" karıştırılmamalı."""
    secimler = ",\n               ".join(
        f"count(*) FILTER (WHERE {i} = ANY(labels)) AS {ad}"
        for i, ad in enumerate(LABEL_ADLARI)
    )
    return await db.fetch(
        f"""
        SELECT date_trunc('week', created_at)::date AS hafta,
               count(*) AS yorum_adet,
               {secimler}
        FROM business_comments
        WHERE business_id = $1
          AND classified = true
          AND status = 'visible'
          AND created_at > now() - make_interval(weeks => $2)
        GROUP BY 1 ORDER BY 1
        """,
        business_id, weeks,
    )


# --- #56 — Hijyen/şikâyet uyarı rozeti (tüketiciye görünür) ------------------
#
# Veri ZATEN hazır (label_trend ile aynı desen, #27'de işletme paneline yazılıyordu);
# bu fonksiyon aynı sayacı TÜKETİCİYE taşıyor. Yeni sorgu değil — mevcut FILTER
# (WHERE 0 = ANY(labels)) desenini tek bir eşik karşılaştırmasına indirger.

async def hijyen_uyarisi(db: DB, business_id: UUID) -> bool:
    """Son 7 gündeki hijyen etiketli yorum sayısı önceki 7 güne göre kayda değer
    arttıysa True. Eşik: son 7 günde >=3 VE önceki 7 güne göre >=2x — az sayıda
    yorumla ("1 yorum, 1 hijyen" gibi) yanlış alarm vermesin diye ikisi birden.
    """
    row = await db.fetchrow(
        """
        SELECT
            count(*) FILTER (
                WHERE 0 = ANY(labels) AND created_at > now() - interval '7 days'
            ) AS son_7_gun,
            count(*) FILTER (
                WHERE 0 = ANY(labels)
                  AND created_at <= now() - interval '7 days'
                  AND created_at > now() - interval '14 days'
            ) AS onceki_7_gun
        FROM business_comments
        WHERE business_id = $1 AND classified = true AND status = 'visible'
        """,
        business_id,
    )
    son, onceki = row["son_7_gun"], row["onceki_7_gun"]
    return son >= 3 and son >= 2 * max(onceki, 1)


# --- #58 — Admin: şehir/ilçe duygu haritası -----------------------------------
#
# label_trend'in (haftaya göre GROUP BY, TEK işletme) aynı deseni — burada ilçeye
# göre GROUP BY, TÜM işletmeler. Yeni bir fikir değil, aynı sorgunun eksenini
# değiştirmek.

async def duygu_haritasi(db: DB, plaka: str, gun: int) -> list[asyncpg.Record]:
    """Bir ilin her ilçesindeki etiket sayılarını döner (8 etiket ayrı sütun).

    `plaka`: businesses.city ile aynı sözleşme — PLAKA KODU ("06"), şehir adı değil
    (geo_tools.py'deki get_businesses_by_city / mobil CitySelector ile aynı format).
    classified=false yorumlar sayılmaz (label_trend ile aynı gerekçe)."""
    secimler = ",\n               ".join(
        f"count(*) FILTER (WHERE {i} = ANY(c.labels)) AS {ad}"
        for i, ad in enumerate(LABEL_ADLARI)
    )
    return await db.fetch(
        f"""
        SELECT b.district AS ilce,
               count(*) AS yorum_adet,
               {secimler}
        FROM business_comments c
        JOIN businesses b ON b.business_id = c.business_id
        WHERE b.city = $1
          AND c.classified = true
          AND c.status = 'visible'
          AND c.created_at > now() - make_interval(days => $2)
          AND b.district IS NOT NULL
        GROUP BY b.district
        ORDER BY yorum_adet DESC
        """,
        plaka, gun,
    )


# --- #15 — Yorum özeti (LLM) için ham girdi ----------------------------------

async def recent_comments_for_summary(db: DB, business_id: UUID, limit: int) -> list[str]:
    """Özet üretmek için en yeni sınıflandırılmış yorum metinleri (yalnız metin).

    Chatbot servisi bunu internal uçtan ister; LLM çağrısı İSTEK YOLUNDA değil,
    stream:comment işlendikten SONRA yapılır (kullanıcı beklemez)."""
    rows = await db.fetch(
        """
        SELECT comment FROM business_comments
        WHERE business_id = $1 AND status = 'visible'
        ORDER BY created_at DESC LIMIT $2
        """,
        business_id, limit,
    )
    return [r["comment"] for r in rows]


# --- #18 — Hesap silme (KVKK) ------------------------------------------------

async def delete_business_data(pool: asyncpg.Pool, business_id: UUID, anonim_id: UUID) -> None:
    """Bir kimliğin İŞLETME tarafındaki tüm izini siler — İDEMPOTENT (kayıt yoksa da sorunsuz).

    İKİ FARKLI DAVRANIŞ, tek gerekçeyle:
      1. Kendi işletme profili + verdiği oylar + check-in'leri → SİLİNİR (kişisel veri).
         businesses satırı gidince business_stats/stars/comments CASCADE ile gider.
      2. Başkalarının işletmelerine yazdığı YORUMLAR → SİLİNMEZ, ANONİMLEŞTİRİLİR
         (sender_id → sabit 'silinmiş kullanıcı' UUID'si).
         Silmek, işletmelerin ortalamasını ve etiket sayaçlarını geriye dönük bozar;
         KVKK kişisel veriyi hedefler, yorum METNİNİ değil. (Karar: faz1.md #18.)

    Sıra önemli: önce başkasına verilen oy/yorum, sonra kendi profili (CASCADE)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Oy verdiği işletmeler RETURNING ile toplanır: business_stats bir ÖNBELLEK, oy
            # satırı silinince kendiliğinden düzelmez. Yeniden hesaplanmazsa silinen kişinin
            # oyu, o işletmeye biri yeni oy verene kadar ortalamada "hayalet" olarak kalır
            # (test raporu 2026-11-24 #0). Kendi işletmesi aşağıdaki CASCADE ile gider.
            oy_verilenler = {
                r["business_id"] for r in await conn.fetch(
                    "DELETE FROM business_stars WHERE sender_id = $1 RETURNING business_id",
                    business_id,
                )
            }
            # #46 KVKK — kişinin BAŞKA işletmelere yaptığı check-in'ler de kişisel veridir
            # (konum + zaman geçmişi). Kendi işletmesininkiler aşağıdaki CASCADE ile gider.
            # Bu satır atlanırsa hesap silinmiş olmasına rağmen konum geçmişi sistemde kalır.
            await conn.execute("DELETE FROM check_ins WHERE user_id = $1", business_id)
            # Faz 10/11 — başka işletmelerdeki rezervasyonları ve "haber ver" abonelikleri kişisel veri.
            await conn.execute("DELETE FROM rezervasyonlar WHERE user_id = $1", business_id)
            await conn.execute("DELETE FROM doluluk_abonelik WHERE user_id = $1", business_id)
            await conn.execute("DELETE FROM business_comment_votes WHERE voter_id = $1", business_id)
            await conn.execute("DELETE FROM business_comment_reports WHERE reporter_id = $1", business_id)
            await conn.execute(
                "UPDATE business_comments SET sender_id = $2 WHERE sender_id = $1",
                business_id, anonim_id,
            )
            # #51 KVKK — çekiliş katılımı ve kuponları da kişisel veridir (kim nereye
            # gitti, ne kazandı). Kendi işletmesinin çekilişleri aşağıdaki CASCADE ile
            # gider; bunlar BAŞKA işletmelerin çekilişlerine katılımı.
            #
            # ⚠️ Kupon ANONİMLEŞTİRİLMİYOR, SİLİNİYOR — cekilis.md §KVKK "kullanılmış
            # kupon ANONIM_KULLANICI'ya devredilir" diyor ama bu UYGULANAMAZ:
            # cekilis_kuponlar'da UNIQUE (cekilis_id, user_id) var, aynı çekilişte
            # kazanmış iki kullanıcı hesabını silerse ikisi de aynı anonim kimliğe
            # düşer ve ikinci UPDATE kısıtı ihlal ederdi. Silmek ayrıca yukarıdaki
            # check_ins davranışıyla TUTARLI: kuponun açtığı check-in zaten siliniyor,
            # kuponu tutmanın tek başına bir anlamı kalmıyor. Promosyon puanının
            # ortalamadan dışlanması bundan ETKİLENMEZ — o, anonimleştirilen yorumun
            # üstündeki `promosyon_ziyareti` bayrağına bakar, kupona değil.
            #
            # ÇEKİLMİŞ çekilişler istisna (güvenlik denetimi 2026-09-25): orada katılım ve
            # kupon satırı kanıtın parçası. Skor HMAC(tohum, "cekilis_id:user_id") olduğu için
            # satırı silmek de, user_id'yi rastgele kimlikle değiştirmek de bağımsız doğrulamayı
            # bozar — çekiliş hileli görünürdü. Satır KALIR: hesap silinince kimlik (auth) ve
            # profil (user) gittiği için bu UUID artık hiçbir kişiye bağlanamayan bir takma ad;
            # konum/isim gibi kişisel alan taşımaz. Açık çekilişlerde eskisi gibi silinir.
            await conn.execute(
                "DELETE FROM cekilis_katilimlar WHERE user_id = $1 AND cekilis_id IN "
                "(SELECT cekilis_id FROM cekilisler WHERE durum <> 'cekildi')",
                business_id,
            )
            await conn.execute(
                "DELETE FROM cekilis_kuponlar WHERE user_id = $1 AND cekilis_id IN "
                "(SELECT cekilis_id FROM cekilisler WHERE durum <> 'cekildi')",
                business_id,
            )
            # Kendi profili (varsa): stats/stars/comments CASCADE ile birlikte gider.
            await conn.execute("DELETE FROM businesses WHERE business_id = $1", business_id)
            # Aynı transaction'da: ya oylar silinir VE ortalamalar düzelir, ya hiçbiri.
            # recompute_stats idempotent ve kaynak tablodan baştan üretir.
            for bid in oy_verilenler - {business_id}:
                await recompute_stats(conn, bid)


# ---------------------------------------------------------------------------
# İşletme Chef'i (Faz 13.6 · chef-v2.md §25) — salt okunur özetler
# ---------------------------------------------------------------------------
async def iki_hafta(db: DB, business_id: UUID) -> asyncpg.Record:
    """Bu hafta (son 7 gün) ve geçen hafta (7–14 gün önce): oy sayısı, ortalama, yorum sayısı."""
    return await db.fetchrow(
        """
        SELECT
          count(*) FILTER (WHERE s.created_at > now() - interval '7 days')                    AS bu_oy,
          avg(s.star_value) FILTER (WHERE s.created_at > now() - interval '7 days')           AS bu_ort,
          count(*) FILTER (WHERE s.created_at <= now() - interval '7 days')                   AS gecen_oy,
          avg(s.star_value) FILTER (WHERE s.created_at <= now() - interval '7 days')          AS gecen_ort,
          (SELECT count(*) FROM business_comments c WHERE c.business_id = $1 AND c.status = 'visible'
              AND c.created_at > now() - interval '7 days')                                  AS bu_yorum,
          (SELECT count(*) FROM business_comments c WHERE c.business_id = $1 AND c.status = 'visible'
              AND c.created_at <= now() - interval '7 days' AND c.created_at > now() - interval '14 days') AS gecen_yorum
        FROM business_stars s
        WHERE s.business_id = $1 AND s.created_at > now() - interval '14 days'
        """,
        business_id,
    )


async def ornek_sikayet(db: DB, business_id: UUID, etiket: int) -> "asyncpg.Record | None":
    """Son 4 haftada verilen etiketi taşıyan en yeni görünür yorum ("düşüşün kaynağı" örneği)."""
    return await db.fetchrow(
        """SELECT comment, created_at FROM business_comments
            WHERE business_id = $1 AND status = 'visible' AND classified = true
              AND $2 = ANY(labels) AND created_at > now() - interval '28 days'
            ORDER BY created_at DESC LIMIT 1""",
        business_id, etiket,
    )


async def vizeler(db: DB, user_id: UUID, plaka: "str | None") -> dict:
    """#31 ilçe vizeleri: kullanıcının puan/yorum verdiği işletmelerin ilçeleri. `plaka` yoksa en
    çok ziyaret edilen il. "Sıradaki": o ilde gidilmemiş, en çok işletmesi olan ilçe."""
    gidilen = await db.fetch(
        """
        SELECT b.city, b.district, count(*) AS sayi
          FROM businesses b
         WHERE b.district IS NOT NULL AND b.business_id IN (
               SELECT business_id FROM business_stars WHERE sender_id = $1
               UNION SELECT business_id FROM business_comments WHERE sender_id = $1)
         GROUP BY b.city, b.district
        """,
        user_id,
    )
    if plaka is None:
        iller: dict = {}
        for r in gidilen:
            iller[r["city"]] = iller.get(r["city"], 0) + r["sayi"]
        plaka = max(iller, key=iller.get) if iller else None
    if plaka is None:
        return {"plaka": None, "toplam_ilce": 0, "ilceler": [], "siradaki": None}
    ilceler = sorted({r["district"] for r in gidilen if r["city"] == plaka})
    toplam = await db.fetchval("SELECT count(*) FROM districts WHERE city_plate = $1", plaka)
    siradaki = await db.fetchval(
        """SELECT district FROM businesses
            WHERE city = $1 AND district IS NOT NULL AND NOT (district = ANY($2::text[]))
            GROUP BY district ORDER BY count(*) DESC, district LIMIT 1""",
        plaka, ilceler,
    )
    return {"plaka": plaka, "toplam_ilce": toplam or 0, "ilceler": ilceler, "siradaki": siradaki}
