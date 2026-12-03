"""menu_items + food_categories — ham SQL (asyncpg).

menu_items SABİT veriyi tutar; oynak sayaçlar menu_stats'ta. Öğe oluşturulunca
menu_stats'ta da (varsayılan sıfırlarla) bir satır açılır (1:1) — tek transaction.
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

# MenuItemOut için ortak kolon listesi (SABİT alanlar).
_COLS = """
    menu_id, business_id, food_name, food_description, food_price,
    food_photo_url, category_ids, active, diet_tags, created_at, updated_at
"""

# JOIN'li sorgular icin "m." onekli kolon listesi. menu_items ve menu_stats'ta
# AYNI ADLI kolonlar var (updated_at) — nitelendirilmezse "column reference is
# ambiguous" hatasi aliniyor (#37 yazilirken tam da bu oldu).
_M_COLS = ", ".join("m." + k.strip() for k in _COLS.split(",") if k.strip())

# #11 — Kapali sozluk. Serbest metin ("glutensiz"/"GLUTENSIZ"/"gluten-free") uc ayri
# deger uretir ve filtreyi SESSIZCE yaniltirdi; alerjik kullanici icin bu tehlikeli.
# DB'de CHECK ile de zorlaniyor — istemciye guvenilmez.
GECERLI_DIYET_ETIKETLERI = frozenset({
    "vejetaryen", "vegan", "glutensiz", "laktozsuz",
    "helal", "aci", "findik_iceriyor", "deniz_urunu",
})


_TR, _SADE = "ıİIşŞğĞüÜöÖçÇâÂ", "iiissgguuooccaa"


def _sadelestir(metin: str) -> str:
    return metin.translate(str.maketrans(_TR, _SADE)).lower()


async def create_menu_item(
    pool: asyncpg.Pool,
    business_id: UUID,
    *,
    food_name: str,
    food_description: str | None,
    food_price: float,
    food_photo_url: str | None,
    category_ids: list[int],
    diet_tags: list[str] | None = None,
) -> asyncpg.Record:
    """menu_items satırını oluşturur + menu_stats'ta 1:1 boş satır açar + fiyat geçmişine
    BAŞLANGIÇ kaydını düşer (tek transaction).

    #24 — başlangıç fiyatı neden yazılıyor: yazılmasaydı ilk zamda "önceki fiyat"
    bilinmez, ilk değişim yüzdesi hesaplanamazdı."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO menu_items
                    (business_id, food_name, food_description, food_price, food_photo_url,
                     category_ids, diet_tags)
                VALUES ($1, $2, $3, $4, $5, $6, $7::text[])
                RETURNING {_COLS}
                """,
                business_id, food_name, food_description, food_price, food_photo_url,
                category_ids, diet_tags or [],
            )
            await conn.execute("INSERT INTO menu_stats (menu_id) VALUES ($1)", row["menu_id"])
            await conn.execute(
                "INSERT INTO price_history (menu_id, old_price, new_price) VALUES ($1, NULL, $2)",
                row["menu_id"], food_price,
            )
    return row


async def list_by_diet(
    db: DB, tags: list[str], limit: int, offset: int,
    business_ids: list[UUID] | None = None,
    exclude: list[str] | None = None,
) -> list[asyncpg.Record]:
    """#11 — Diyet etiketine gore aktif menu ogeleri.

    `diet_tags @> $1`: ISTENEN ETIKETLERIN HEPSINI iceren ogeler ("vegan VE glutensiz").
    Herhangi birini (`&&`) degil hepsini istiyoruz — alerjisi olan biri icin "ya biri ya
    digeri" yanlis cevaptir. GIN indeksi @> operatorunu dogrudan kullanir.

    business_ids verilirse sehir/konum filtresiyle birlestirilir (id'ler business
    servisinden gelir — cross-DB join YOK)."""
    if business_ids is not None:
        return await db.fetch(
            f"""
            SELECT {_COLS} FROM menu_items
             WHERE active AND diet_tags @> $1::text[] AND NOT (diet_tags && $5::text[])
               AND business_id = ANY($2::uuid[])
             ORDER BY created_at DESC
             LIMIT $3 OFFSET $4
            """,
            tags, business_ids, limit, offset, exclude or [],
        )
    return await db.fetch(
        f"""
        SELECT {_COLS} FROM menu_items
         WHERE active AND diet_tags @> $1::text[] AND NOT (diet_tags && $4::text[])
         ORDER BY created_at DESC
         LIMIT $2 OFFSET $3
        """,
        tags, limit, offset, exclude or [],
    )


async def get_menu_item(db: DB, menu_id: UUID) -> asyncpg.Record | None:
    """Tek menü öğesini getirir (sahiplik kontrolü + detay için). Yoksa None."""
    return await db.fetchrow(f"SELECT {_COLS} FROM menu_items WHERE menu_id = $1", menu_id)


async def list_by_business(
    db: DB, business_id: UUID, *, include_inactive: bool = False,
) -> list[asyncpg.Record]:
    """Bir işletmenin menü öğeleri (en yeni önce). Varsayılan yalnız AKTİF (cache'lenen
    herkese açık sorgu); include_inactive=True sahibin "Menüm" ekranı içindir."""
    return await db.fetch(
        f"SELECT {_COLS} FROM menu_items WHERE business_id = $1 AND ($2 OR active) "
        "ORDER BY created_at DESC",
        business_id, include_inactive,
    )


# --- Curated (ana sayfa menü rafları) ----------------------------------------
# Menü öğesi SABİT kolonları (m. önekli, _COLS ile aynı) döner; oynak menu_stats router'da
# _attach_stats ile TAZE bindirilir. business_ids: None → tüm iller ('Tümü'); [id..] → o ildeki
# işletmelerin menüleri (business servisinin aggregator'ından gelir). MIN_RATED: az veride 1.
_CURATED_COLS = (
    "m.menu_id, m.business_id, m.food_name, m.food_description, m.food_price, "
    "m.food_photo_url, m.category_ids, m.active, m.created_at, m.updated_at"
)
MIN_RATED = 1


async def curated(
    db: DB, kind: str, business_ids: "list[UUID] | None", limit: int,
) -> list[asyncpg.Record]:
    """Ana sayfa menü rafı. kind:
       - best_pp    → en iyi fiyat/performans (average_price_performance, en az MIN_RATED oy).
       - top_rated  → en beğenilen menüler (average_star, en az MIN_RATED oy).
       - newest     → en son eklenen menüler; oy ŞARTI YOK (değerlendirmesi olmayan şehirde boş raf olmasın).
    business_ids None → il filtresi yok; [] (boş) → boş liste (o ilde işletme yok);
    [id..] → yalnızca o işletmelerin menüleri. Bilinmeyen kind → boş liste."""
    if business_ids is not None and len(business_ids) == 0:
        return []                                  # şehir seçili ama o ilde işletme yok
    if kind == "best_pp":
        kosul, order = f"s.count_price_performance >= {MIN_RATED}", "s.average_price_performance DESC, s.count_price_performance DESC"
    elif kind == "top_rated":
        kosul, order = f"s.count_star >= {MIN_RATED}", "s.average_star DESC, s.count_star DESC"
    elif kind == "newest":
        # İşletme başına TEK öğe (en pahalısı = genelde ana yemek), sonra aynı ada TEK öğe. Yoksa raf
        # son eklenen işletmelerin garnitürleriyle dolup "Patates, İskender, Patates…" diye tekrar ediyordu.
        return await db.fetch(
            f"""
            SELECT * FROM (
                SELECT DISTINCT ON (lower(t.food_name)) * FROM (
                    SELECT DISTINCT ON (m.business_id) {_CURATED_COLS}
                    FROM menu_items m JOIN menu_stats s USING (menu_id)
                    WHERE m.active AND ($2::uuid[] IS NULL OR m.business_id = ANY($2::uuid[]))
                    ORDER BY m.business_id, m.food_price DESC
                ) t
                ORDER BY lower(t.food_name), t.created_at DESC
            ) u
            ORDER BY u.created_at DESC
            LIMIT $1
            """,
            limit, business_ids,
        )
    else:
        return []
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS}
        FROM menu_items m JOIN menu_stats s USING (menu_id)
        WHERE m.active AND {kosul}
          AND ($2::uuid[] IS NULL OR m.business_id = ANY($2::uuid[]))
        ORDER BY {order}
        LIMIT $1
        """,
        limit, business_ids,
    )


async def update_menu_item(
    pool: asyncpg.Pool,
    menu_id: UUID,
    *,
    food_name: str,
    food_description: str | None,
    food_price: float,
    food_photo_url: str | None,
    category_ids: list[int],
    active: bool,
    old_price: float | None = None,
    diet_tags: list[str] | None = None,
) -> asyncpg.Record | None:
    """SABİT alanların tamamını yazar (çağıran mevcutla birleştirir → kısmi PATCH etkisi).
    updated_at yenilenir (cache invalidasyonunun tetikleyicisi).

    #24 — fiyat GERÇEKTEN değiştiyse aynı transaction içinde price_history'ye satır düşer.
    Değişmediyse yazılmaz: her düzenlemede satır atmak seriyi anlamsız tekrarla şişirirdi."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                UPDATE menu_items SET
                    food_name        = $2,
                    food_description = $3,
                    food_price       = $4,
                    food_photo_url   = $5,
                    category_ids     = $6,
                    active           = $7,
                    -- #11 — COALESCE: diet_tags VERİLMEZSE mevcut etiketler KORUNUR.
                    -- Diğer alanların aksine (çağıran onları mevcutla birleştiriyor)
                    -- etiketler burada korunuyor; bir düzenlemede unutulan alan yüzünden
                    -- "glutensiz" işaretinin sessizce kaybolması alerjik kullanıcı için
                    -- tehlikeli olurdu.
                    diet_tags        = COALESCE($8::text[], diet_tags),
                    updated_at       = now()
                WHERE menu_id = $1
                RETURNING {_COLS}
                """,
                menu_id, food_name, food_description, food_price, food_photo_url,
                category_ids, active, diet_tags,
            )
            if row is not None and old_price is not None and old_price != food_price:
                await conn.execute(
                    "INSERT INTO price_history (menu_id, old_price, new_price) VALUES ($1, $2, $3)",
                    menu_id, old_price, food_price,
                )
    return row


async def soft_delete(db: DB, menu_id: UUID) -> None:
    """Menüden kaldır = active=false (geçmiş/istatistik korunur). Sert silme yok."""
    await db.execute("UPDATE menu_items SET active = false, updated_at = now() WHERE menu_id = $1", menu_id)


async def ilgilenen_kullanicilar(db: DB, menu_id: UUID) -> list[UUID]:
    """#61 — fiyat değişim bildirimi hedef kitlesi: bu öğeye yıldız verenler + yorum yazanlar.

    UNION kendiliğinden tekilleştirir (biri hem yıldız hem yorum bırakmışsa tek satır)."""
    rows = await db.fetch(
        """
        SELECT sender_id FROM menu_stars WHERE menu_id = $1
        UNION
        SELECT sender_id FROM menu_comments WHERE menu_id = $1
        """,
        menu_id,
    )
    return [r["sender_id"] for r in rows]


async def list_food_categories(db: DB) -> list[asyncpg.Record]:
    """22 yemek kategorisi (food_id + ad). Statik → cache'lenir."""
    return await db.fetch("SELECT food_id, food_name FROM food_categories ORDER BY food_id")


async def upsert_star(
    db: DB, menu_id: UUID, sender_id: UUID, star_value: float,
    *, level: int = 0, check_in_id: UUID | None = None,
) -> int:
    """Kullanıcının bir yemeğe yıldızı — UNIQUE(sender_id, menu_id) → tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron).

    #49 — Kademe DIŞARIDAN gelir: menu servisi konuma erişemez (database-per-service),
    kararı business servisi verir (internal/active-check-in). Burada yalnızca sonuç yazılır.

    Kademe YAPIŞKAN (GREATEST) — business tarafıyla aynı gerekçe: kullanıcı oy hakkını
    orada bulunarak kazandı, sonradan puanını düzeltmesi cezalandırılmamalı.
    Dönen: satırın nihai kademesi."""
    row = await db.fetchrow(
        """
        INSERT INTO menu_stars (sender_id, menu_id, star_value, verification_level, check_in_id)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (sender_id, menu_id) DO UPDATE SET
            star_value         = EXCLUDED.star_value,
            verification_level = GREATEST(menu_stars.verification_level,
                                          EXCLUDED.verification_level),
            check_in_id        = COALESCE(menu_stars.check_in_id, EXCLUDED.check_in_id),
            updated_at         = now()
        RETURNING verification_level
        """,
        sender_id, menu_id, star_value, level, check_in_id,
    )
    return int(row["verification_level"])


async def get_user_star(db: DB, menu_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU yemeğe verdiği yıldız (varsa). Yoksa None (henüz oy vermemiş).
    Mobil, menü sayfasını açınca 'önceki oyunu dolu göstermek' için çağırır."""
    row = await db.fetchrow(
        "SELECT star_value FROM menu_stars WHERE menu_id = $1 AND sender_id = $2",
        menu_id, sender_id,
    )
    return row["star_value"] if row is not None else None


async def upsert_price_performance(
    db: DB, menu_id: UUID, sender_id: UUID, value: float,
    *, level: int = 0, check_in_id: UUID | None = None,
) -> int:
    """Kullanıcının bir yemeğe fiyat/performansı — tekrar verirse GÜNCELLER.
    Ortalama BURADA hesaplanmaz: event → Rating Worker → recompute_stats (asenkron).

    Fiyat/performans da korunuyor (#49): "ucuz ama kötü" iddiası da en az yıldız kadar
    manipülasyona açık, üstelik #24 fiyat endeksini de besliyor."""
    row = await db.fetchrow(
        """
        INSERT INTO price_performance
            (sender_id, menu_id, price_performance_value, verification_level, check_in_id)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (sender_id, menu_id) DO UPDATE SET
            price_performance_value = EXCLUDED.price_performance_value,
            verification_level      = GREATEST(price_performance.verification_level,
                                               EXCLUDED.verification_level),
            check_in_id             = COALESCE(price_performance.check_in_id,
                                               EXCLUDED.check_in_id),
            updated_at              = now()
        RETURNING verification_level
        """,
        sender_id, menu_id, value, level, check_in_id,
    )
    return int(row["verification_level"])


async def get_user_price_performance(db: DB, menu_id: UUID, sender_id: UUID) -> float | None:
    """Kullanıcının BU yemeğe verdiği fiyat/performans (varsa). Yoksa None."""
    row = await db.fetchrow(
        "SELECT price_performance_value FROM price_performance WHERE menu_id = $1 AND sender_id = $2",
        menu_id, sender_id,
    )
    return row["price_performance_value"] if row is not None else None


# menu_comments'ten dışarı verilen kolonlar (labels/classified NLP'nin iç alanları — verilmez).
_COMMENT_COLS = ("comment_id, sender_id, comment, created_at, "
                 "verification_level, verified_at_location, check_in_id, "
                 "photo_urls, edited_at")


async def add_comment(
    pool: asyncpg.Pool, menu_id: UUID, sender_id: UUID, comment: str,
    *, level: int = 0, check_in_id: UUID | None = None,
    photo_urls: list[str] | None = None,
) -> asyncpg.Record:
    """Yorumu ekler + menu_stats.count_command'i 1 artırır (tek transaction) → sayaç ANINDA taze.
    classified=false (varsayılan) → NLP Worker sonra labels'ı doldurur.

    #49 — Kademe dışarıdan gelir (business servisinin kararı). Doğrulanmamış yorum
    YİNE KAYDEDİLİR — kimse susturulmaz, yalnızca sayaca girmez."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO menu_comments
                    (sender_id, menu_id, comment, verification_level,
                     verified_at_location, check_in_id, photo_urls)
                VALUES ($1, $2, $3, $4, $4::smallint > 0, $5, $6::text[])
                RETURNING {_COMMENT_COLS}
                """,
                sender_id, menu_id, comment, level, check_in_id, photo_urls or [],
            )
            await conn.execute(
                """UPDATE menu_stats
                      SET count_command = count_command + 1,
                          count_command_verified = count_command_verified
                              + CASE WHEN $2 > 0 THEN 1 ELSE 0 END
                    WHERE menu_id = $1""",
                menu_id, level,
            )
    return row


async def list_comments(db: DB, menu_id: UUID, limit: int, offset: int) -> list[asyncpg.Record]:
    """Bir yemeğin yorumları (en yeni önce, sayfalı). Yazar adı/avatarı MOBİLDE User servisinden
    sender_id ile çözülür (database-per-service — burada yalnızca sender_id döner)."""
    return await db.fetch(
        f"""
        SELECT {_COMMENT_COLS} FROM menu_comments
        WHERE menu_id = $1
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        menu_id, limit, offset,
    )


async def get_comment(db: DB, comment_id: UUID) -> asyncpg.Record | None:
    """Tek yorum (sahiplik kontrolü için sender_id + menu_id ile). Yoksa None."""
    return await db.fetchrow(
        "SELECT comment_id, sender_id, menu_id FROM menu_comments WHERE comment_id = $1",
        comment_id,
    )


async def delete_comment(pool: asyncpg.Pool, comment_id: UUID, menu_id: UUID) -> None:
    """Yorumu siler; sayaçları YALNIZ satır gerçekten silindiyse düşer (business ikiziyle aynı)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            silinen = await conn.fetchrow(
                "DELETE FROM menu_comments WHERE comment_id = $1 RETURNING labels, classified",
                comment_id,
            )
            if silinen is None:
                return
            await conn.execute(
                "UPDATE menu_stats SET count_command = GREATEST(count_command - 1, 0) WHERE menu_id = $1",
                menu_id,
            )
            if silinen["classified"] and silinen["labels"]:
                await _menu_istatistik_kaydir(conn, menu_id, silinen["labels"], -1)


async def classify_comment(pool: asyncpg.Pool, comment_id: UUID, labels: list[int]) -> bool:
    """NLP sonucu geri yazar — İDEMPOTENT: yorumu (labels + classified=true) yazar VE
    menu_statistic[3]'ü toplar; AMA yalnızca yorum HENÜZ sınıflandırılmamışsa (çift sayım YOK).

    menu_statistic = [kötü, iyi, belirsiz]. Gruplama ESKİ Menu_Cronjob mantığının BİREBİR aynısı
    (flag dahil): bir yorumda ilk sorun etiketi (0–5) → [0] (kötü, en fazla 1); genel_olumlu (6) →
    [1] (iyi); diğer (7=belirsiz VEYA aynı yorumdaki fazladan sorun etiketleri) → [2] (belirsiz).
    True = yeni sınıflandırıldı."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE menu_comments SET labels = $2, classified = true
                WHERE comment_id = $1 AND classified = false
                RETURNING menu_id
                """,
                comment_id, labels,
            )
            if row is None:
                return False   # zaten sınıflandırılmış (ya da yorum yok) → idempotent no-op
            # Atomik artış (business ikizindeki gerekçe: eşzamanlı tüketicide kayıp artış).
            await _menu_istatistik_kaydir(conn, row["menu_id"], labels, +1)
    return True


async def user_activity(db: DB, user_id: UUID) -> dict:
    """#34 — Kullanicinin MENU tarafindaki etkinligi (business ikizinin karsiligi).

    En cok puan verilen kategori de burada cikiyor: category_ids menu_items'ta,
    yani bu bilgi baska hicbir servisten hesaplanamaz."""
    row = await db.fetchrow(
        """
        SELECT
            (SELECT count(*) FROM menu_comments WHERE sender_id = $1)      AS yorum,
            (SELECT count(*) FROM menu_stars    WHERE sender_id = $1)      AS oy,
            (SELECT count(*) FROM price_performance WHERE sender_id = $1)  AS fp,
            (SELECT round(avg(star_value)::numeric, 2) FROM menu_stars
              WHERE sender_id = $1)                                        AS ort_oy,
            -- Test raporu #14: profildeki "Doğrulanmış oy" yalnız işletme oylarını sayıyordu.
            (SELECT count(*) FROM menu_stars
              WHERE sender_id = $1 AND verification_level > 0)              AS dogrulanmis_oy
        """,
        user_id,
    )
    # En cok puan verilen kategori: dizi acilir, sayilir, en buyugu alinir.
    kat = await db.fetchrow(
        """
        SELECT c.food_id, c.food_name, count(*) AS n
          FROM menu_stars s
          JOIN menu_items m USING (menu_id)
          CROSS JOIN LATERAL unnest(m.category_ids) AS kid
          JOIN food_categories c ON c.food_id = kid
         WHERE s.sender_id = $1
         GROUP BY c.food_id, c.food_name
         ORDER BY n DESC
         LIMIT 1
        """,
        user_id,
    )
    return {
        "yorum": int(row["yorum"]),
        "oy": int(row["oy"]),
        "fiyat_performans": int(row["fp"]),
        "ortalama_verilen_puan": float(row["ort_oy"]) if row["ort_oy"] is not None else None,
        "en_cok_puanlanan_kategori": kat["food_name"] if kat else None,
        "dogrulanmis_oy": int(row["dogrulanmis_oy"]),
    }


async def recommend_for_user(
    db: DB, user_id: UUID, limit: int, business_ids: list[UUID] | None = None,
) -> list[asyncpg.Record]:
    """#37 — Kullaniciya yemek onerisi (ICERIK TABANLI, skor bilesenli) — Chef v2 v1.

    MANTIK: kullanicinin YUKSEK puan verdigi (>= 4) kategorilerde, HENUZ DENEMEDIGI
    yemekler; her aday asagidaki agirliklarla puanlanir (hafiza/chef-v2.md §15, §18):

        skor = 0.40 kategori_uyumu   (begenilen kategori agirligi / en buyuk agirlik,
                                      "daha cok boyle" +, "bu mutfak degil" -)
             + 0.30 bayes_yildiz/5   ((ort*oy + 5*3.5)/(oy+5): 2 oylu 5,0 one firlamasin)
             + 0.15 fp/10            (F/P oyu yoksa notr 0.5)
             + 0.15 yorum_orani      ((iyi+1)/(iyi+kotu+2), menu_statistic=[kotu,iyi,belirsiz])
             + 0.05 yeni_isletme     (kullanicinin hic puanlamadigi isletme)
             - cezalar               ("uzak" denen isletme 0.25, "pahali" esiginin ustu 0.25)

    Geri bildirim (oneri_geri_bildirim): "bana gore degil" denen yemek 30 gun, "gittim"
    denen KALICI olarak onerilmez. CESITLILIK: ayni kategoriden en fazla 1 oneri.
    Bilesenler satirla doner; gerekce metni router'da (oneri_gerekcesi) uretilir —
    LLM gerekce UYDURMAZ, bu sayilari cumleye cevirir.

    NEDEN ISBIRLIKCI FILTRELEME (matris carpanlara ayirma, "sana benzeyen
    kullanicilar sunu begendi") YAPILMADI — bilincli, ve juriye anlatilacak gerekce:
      1. SOGUK BASLANGIC: yeni kullanicinin komsusu yok, yeni yemegin oyu yok.
         Bitirme projesinde gercek kullanici kitlesi olmadigi icin model OGRENECEK
         VERI BULAMAZ — calistigi bile gosterilemez.
      2. Bu SQL bugun calisiyor ve ACIKLANABILIR: her onerinin skor bilesenleri var.
      3. Maliyet/fayda: model egitimi + servis + yeniden egitim dongusu, bu asamada
         aciklanabilirlikten daha az sey kazandirirdi."""
    return await db.fetch(
        f"""
        WITH begenilen AS (
            SELECT kid AS kategori, count(*)::float AS agirlik
              FROM menu_stars s
              JOIN menu_items m USING (menu_id)
              CROSS JOIN LATERAL unnest(m.category_ids) AS kid
             WHERE s.sender_id = $1 AND s.star_value >= 4
             GROUP BY kid
        ),
        gb AS (   -- son 30 gunun geri bildirimi + kalici "gittim"
            SELECT g.menu_id, g.tur, g.neden, m.business_id, m.food_price, m.category_ids
              FROM oneri_geri_bildirim g JOIN menu_items m USING (menu_id)
             WHERE g.user_id = $1
               AND (g.created_at > now() - interval '30 days' OR g.neden = 'gittim')
        ),
        kat_ek AS (
            SELECT kid AS ek_kategori, sum(CASE WHEN tur = 'begen' THEN 1.0
                                 WHEN neden = 'mutfak' THEN -1.5 ELSE 0 END) AS ek
              FROM gb CROSS JOIN LATERAL unnest(gb.category_ids) AS kid
             GROUP BY kid
        ),
        denenen AS (
            SELECT menu_id FROM menu_stars    WHERE sender_id = $1
            UNION SELECT menu_id FROM menu_comments WHERE sender_id = $1
            UNION SELECT menu_id FROM gb WHERE tur = 'begenme'
        ),
        denenen_isletme AS (
            SELECT DISTINCT m.business_id
              FROM menu_stars s JOIN menu_items m USING (menu_id)
             WHERE s.sender_id = $1
        ),
        maks AS (SELECT greatest(max(agirlik), 1) AS m FROM begenilen),
        aday AS (   -- her yemek icin EN UYUMLU kategorisi (DISTINCT ON)
            SELECT DISTINCT ON (m.menu_id)
                   m.menu_id, kid AS kategori, c.food_name AS kategori_adi,
                   least(1.0, greatest(0.0, b.agirlik / maks.m + coalesce(ke.ek, 0) * 0.2)) AS kategori_uyumu
              FROM menu_items m
              JOIN menu_stats st USING (menu_id)
              CROSS JOIN LATERAL unnest(m.category_ids) AS kid
              JOIN begenilen b ON b.kategori = kid
              JOIN food_categories c ON c.food_id = kid
              LEFT JOIN kat_ek ke ON ke.ek_kategori = kid
              CROSS JOIN maks
             WHERE m.active
               AND m.menu_id NOT IN (SELECT menu_id FROM denenen)
               AND st.count_star > 0
               AND ($3::uuid[] IS NULL OR m.business_id = ANY($3::uuid[]))
             ORDER BY m.menu_id, kategori_uyumu DESC
        ),
        puanli AS (
            SELECT a.*,
                   (st.average_star * st.count_star + 5 * 3.5) / (st.count_star + 5) AS bayes_yildiz,
                   st.menu_statistic[2] AS yorum_iyi, st.menu_statistic[1] AS yorum_kotu,
                   (m.business_id NOT IN (SELECT business_id FROM denenen_isletme)) AS yeni_isletme,
                     0.40 * a.kategori_uyumu
                   + 0.30 * ((st.average_star * st.count_star + 5 * 3.5) / (st.count_star + 5)) / 5
                   + 0.15 * (CASE WHEN st.count_price_performance > 0
                                  THEN st.average_price_performance / 10 ELSE 0.5 END)
                   + 0.15 * ((st.menu_statistic[2] + 1)::float
                             / (st.menu_statistic[2] + st.menu_statistic[1] + 2))
                   + 0.05 * (CASE WHEN m.business_id NOT IN (SELECT business_id FROM denenen_isletme)
                                  THEN 1 ELSE 0 END)
                   - (CASE WHEN m.business_id IN (SELECT business_id FROM gb WHERE neden = 'uzak')
                           THEN 0.25 ELSE 0 END)
                   - (CASE WHEN m.food_price >= 0.95 * (SELECT min(food_price) FROM gb WHERE neden = 'pahali')
                           THEN 0.25 ELSE 0 END) AS skor
              FROM aday a
              JOIN menu_items m USING (menu_id)
              JOIN menu_stats st USING (menu_id)
        ),
        cesitli AS (   -- ayni kategoriden en fazla 1 oneri
            SELECT p.*, row_number() OVER (PARTITION BY p.kategori ORDER BY p.skor DESC) AS sira
              FROM puanli p
        )
        SELECT {_M_COLS}, c.skor, c.kategori_adi, c.kategori_uyumu, c.bayes_yildiz,
               c.yorum_iyi, c.yorum_kotu, c.yeni_isletme,
               st.average_star AS o_yildiz, st.count_star AS o_oy,
               st.average_price_performance AS o_fp, st.count_price_performance AS o_fp_oy
          FROM cesitli c JOIN menu_items m USING (menu_id) JOIN menu_stats st USING (menu_id)
         WHERE c.sira = 1
         ORDER BY c.skor DESC
         LIMIT $2
        """,
        user_id, limit, business_ids,
    )


async def oneri_geri_bildirim_yaz(
    db: DB, user_id: UUID, menu_id: UUID, tur: str, neden: str | None,
) -> bool:
    """Chef v2 — "Daha cok boyle / Bana gore degil" geri bildirimi (kullanici x yemek tek
    satir, SON karar gecerli → idempotent upsert). Aktif bir yemek degilse False (404)."""
    row = await db.fetchrow(
        """
        INSERT INTO oneri_geri_bildirim (user_id, menu_id, tur, neden)
        SELECT $1, menu_id, $3, $4 FROM menu_items WHERE menu_id = $2 AND active
        ON CONFLICT (user_id, menu_id)
        DO UPDATE SET tur = EXCLUDED.tur, neden = EXCLUDED.neden, created_at = now()
        RETURNING menu_id
        """,
        user_id, menu_id, tur, neden,
    )
    return row is not None


async def match_names(db: DB, business_id: UUID, adaylar: list[str]) -> list[asyncpg.Record]:
    """#25 — OCR'dan gelen metinleri isletmenin menusuyle eslestirir (TEK SORGU).

    ⚠️ ESLESTIRME NEDEN ZOR: OCR "Adana Durum (Acili)" okur, menude "adana durum"
    yazar. Turkce karakter, parantezli aciklama, buyuk/kucuk harf, satir kirilmasi —
    hepsi ayni yemegi FARKLI gosterir. Tam esitlik ariyan bir sorgu hicbir sey bulmazdi.

    UC KADEMELI ESLESME (skor ile):
      100 → normalize edilmis tam esitlik
       80 → menu adi OCR metninin ICINDE gecer ("Adana Durum (Acili)" ⊃ "adana durum")
       60 → OCR metni menu adinin icinde gecer (kisaltilmis okuma: "kebap" ⊂ "adana kebap")

    ⚠️ BULANIK ESLESME (trigram/Levenshtein) BILEREK YOK: pg_trgm kurulu degil ve
    kurulsa bile "esik ne olmali" sorusu olculmeden cevaplanamaz. Yanlis eslesme
    kullaniciya BASKA BIR YEMEGIN puanini gosterir — sessiz ve yaniltici bir hata.
    Eslesmeyeni "eslesmedi" diye dondurmek, yanlis eslestirmekten iyidir.

    N+1 KIRILDI: 20 satirlik bir menu fotografi icin 20 sorgu yerine TEK sorgu
    (unnest ile aday listesi dizi olarak geciliyor)."""
    if not adaylar:
        return []
    return await db.fetch(
        f"""
        WITH aday AS (
            SELECT DISTINCT _tr_lower(btrim(a)) AS metin
              FROM unnest($2::text[]) AS a
             WHERE length(btrim(a)) >= 3          -- 1-2 harflik OCR curufu elenir
        )
        SELECT DISTINCT ON (aday.metin)
               aday.metin AS ocr_metni,
               {_M_COLS},
               st.average_star, st.count_star,
               st.average_price_performance, st.count_price_performance,
               st.count_command, st.menu_statistic,
               st.average_star_verified, st.count_star_verified,
               st.average_price_performance_verified, st.count_price_performance_verified,
               st.count_command_verified,
               CASE
                   WHEN _tr_lower(m.food_name) = aday.metin THEN 100
                   WHEN aday.metin LIKE '%' || _tr_lower(m.food_name) || '%' THEN 80
                   ELSE 60
               END AS skor
          FROM aday
          JOIN menu_items m
            ON m.business_id = $1 AND m.active
           AND (_tr_lower(m.food_name) = aday.metin
                OR aday.metin LIKE '%' || _tr_lower(m.food_name) || '%'
                OR _tr_lower(m.food_name) LIKE '%' || aday.metin || '%')
          JOIN menu_stats st USING (menu_id)
         ORDER BY aday.metin, skor DESC, st.count_star DESC
        """,
        business_id, adaylar,
    )


async def checkin_menu_slots(db: DB, check_in_id: UUID) -> set[str]:
    """#49 — Bu ziyaretle KAÇ FARKLI menü öğesi doğrulandı.

    Sayaç yerine KİMLİK KÜMESİ tutulur, çünkü menü oyu upsert: kullanıcı aynı yemeğin
    puanını değiştirirse kota TEKRAR TÜKETİLMEMELİ. DISTINCT menu_id bunu kendiliğinden
    sağlar — ayrıca aynı öğeye yıldız + yorum + F/P vermek TEK slot sayılır.

    Kota menu_db'de sayılır çünkü sayılacak şey (menü oyları) burada. Business servisi
    kotayı bilmez, yalnızca check_in_id'yi verir. Doğru sınır bu: her servis kendi
    verisini sayar."""
    rows = await db.fetch(
        """
        SELECT DISTINCT menu_id FROM menu_stars        WHERE check_in_id = $1
        UNION
        SELECT DISTINCT menu_id FROM menu_comments     WHERE check_in_id = $1
        UNION
        SELECT DISTINCT menu_id FROM price_performance WHERE check_in_id = $1
        """,
        check_in_id,
    )
    return {str(r["menu_id"]) for r in rows}


async def recompute_stats(db: DB, menu_id: UUID) -> None:
    """menu_stats'ı KAYNAK tablolardan (menu_stars / price_performance / menu_comments) YENİDEN
    hesaplar — idempotent (baştan üretir). Rating/NLP Worker'ın internal ucundan çağrılır.
    menu_stats OYNAK + cache'siz → burayı yazmak menu_items cache'ini ETKİLEMEZ."""
    await db.execute(
        """
        UPDATE menu_stats ms SET
            count_star   = s.cnt,
            total_star   = s.tot,
            average_star = CASE WHEN s.cnt > 0 THEN s.tot / s.cnt ELSE 0 END,
            count_star_verified   = s.cnt_v,
            total_star_verified   = s.tot_v,
            average_star_verified = CASE WHEN s.cnt_v > 0 THEN s.tot_v / s.cnt_v ELSE 0 END,
            count_price_performance   = p.cnt,
            total_price_performance   = p.tot,
            average_price_performance = CASE WHEN p.cnt > 0 THEN p.tot / p.cnt ELSE 0 END,
            count_price_performance_verified   = p.cnt_v,
            total_price_performance_verified   = p.tot_v,
            average_price_performance_verified =
                CASE WHEN p.cnt_v > 0 THEN p.tot_v / p.cnt_v ELSE 0 END,
            count_command = c.cnt,
            count_command_verified = c.cnt_v,
            updated_at    = now()
        FROM
            (SELECT count(*) AS cnt, COALESCE(sum(star_value), 0) AS tot,
                    count(*) FILTER (WHERE verification_level > 0) AS cnt_v,
                    COALESCE(sum(star_value) FILTER (WHERE verification_level > 0), 0) AS tot_v
               FROM menu_stars WHERE menu_id = $1) s,
            (SELECT count(*) AS cnt, COALESCE(sum(price_performance_value), 0) AS tot,
                    count(*) FILTER (WHERE verification_level > 0) AS cnt_v,
                    COALESCE(sum(price_performance_value)
                             FILTER (WHERE verification_level > 0), 0) AS tot_v
               FROM price_performance WHERE menu_id = $1) p,
            (SELECT count(*) AS cnt,
                    count(*) FILTER (WHERE verification_level > 0) AS cnt_v
               FROM menu_comments WHERE menu_id = $1) c
        WHERE ms.menu_id = $1
        """,
        menu_id,
    )


async def stats_for(db: DB, menu_ids: list[UUID]) -> dict[str, asyncpg.Record]:
    """menu_id (str) → istatistik satırı (★/fp/yorum). OYNAK veri; cache'LENMEZ, her
    istekte taze çekilir ve router sabit veriye bindirir. Boş liste → boş sözlük."""
    if not menu_ids:
        return {}
    rows = await db.fetch(
        """
        SELECT menu_id, average_star, count_star,
               average_price_performance, count_price_performance, count_command,
               menu_statistic,
               average_star_verified, count_star_verified,
               average_price_performance_verified, count_price_performance_verified,
               count_command_verified
        FROM menu_stats
        WHERE menu_id = ANY($1::uuid[])
        """,
        menu_ids,
    )
    return {str(r["menu_id"]): r for r in rows}


# ---------------------------------------------------------------------------
# #2 · #3 — Güven katmanı (business_db'deki ikizin aynısı; gerekçe orada)
# ---------------------------------------------------------------------------

# Yorum sıralaması — WHITELIST (SQL'e gömülür, parametre değil).
async def edit_comment(
    pool: asyncpg.Pool, comment_id: UUID, sender_id: UUID,
    comment: str, photo_urls: list[str] | None = None,
) -> asyncpg.Record | None:
    """#22 — Yemek yorumunu düzenler (business tarafındaki ikizinin aynısı).

    `classified = false` + `labels = NULL`: metin değişti, eski etiketler yanlış.
    Router ardından `stream:comment`'e yeniden iş bırakır.

    Eski etiketlerin menu_statistic katkısı AYNI transaction'da düşülür (business
    ikizindeki gerekçe: düzenle-yeniden-sınıflandır döngüsü sayacı şişiriyordu)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            eski = await conn.fetchrow(
                "SELECT labels, classified FROM menu_comments "
                "WHERE comment_id = $1 AND sender_id = $2 FOR UPDATE",
                comment_id, sender_id,
            )
            if eski is None:
                return None
            row = await conn.fetchrow(
                f"""
                UPDATE menu_comments
                   SET comment    = $3,
                       photo_urls = COALESCE($4::text[], photo_urls),
                       edited_at  = now(),
                       classified = false,
                       labels     = NULL
                 WHERE comment_id = $1 AND sender_id = $2
                RETURNING {_COMMENT_COLS}, menu_id
                """,
                comment_id, sender_id, comment, photo_urls,
            )
            if eski["classified"] and eski["labels"]:
                await _menu_istatistik_kaydir(conn, row["menu_id"], eski["labels"], -1)
            return row


_COMMENT_SORT = {
    "new": "c.created_at DESC",
    "helpful": "helpful_score DESC, c.created_at DESC",
    # #49 — doğrulanmışlar önce. idx_menu_comments_trusted ile birebir uyumlu.
    "trusted": "c.verification_level DESC, c.created_at DESC",
}


async def list_comments_v2(
    db: DB, menu_id: UUID, limit: int, offset: int,
    sort: str = "new", viewer_id: UUID | None = None,
) -> list[asyncpg.Record]:
    """Bir yemeğin GÖRÜNÜR yorumları + faydalılık sayaçları (+ isteyenin kendi oyu).

    status='removed' (moderasyon) olanlar listeye GİRMEZ."""
    order = _COMMENT_SORT.get(sort, _COMMENT_SORT["new"])
    return await db.fetch(
        f"""
        SELECT c.comment_id, c.sender_id, c.comment, c.created_at,
               COALESCE(v.up, 0)    AS helpful_up,
               COALESCE(v.down, 0)  AS helpful_down,
               COALESCE(v.score, 0) AS helpful_score,
               mv.vote AS my_vote
        FROM menu_comments c
        LEFT JOIN LATERAL (
            SELECT count(*) FILTER (WHERE vote = 1)  AS up,
                   count(*) FILTER (WHERE vote = -1) AS down,
                   COALESCE(sum(vote), 0)            AS score
            FROM menu_comment_votes mvv WHERE mvv.comment_id = c.comment_id
        ) v ON true
        LEFT JOIN menu_comment_votes mv
               ON mv.comment_id = c.comment_id AND mv.voter_id = $4
        WHERE c.menu_id = $1 AND c.status = 'visible'
        ORDER BY {order}
        LIMIT $2 OFFSET $3
        """,
        menu_id, limit, offset, viewer_id,
    )


async def upsert_comment_vote(db: DB, comment_id: UUID, voter_id: UUID, vote: int) -> None:
    """Yararlılık oyu (+1 / -1). Kullanıcı başına tek oy; ters yönde gelirse günceller."""
    await db.execute(
        """
        INSERT INTO menu_comment_votes (comment_id, voter_id, vote)
        VALUES ($1, $2, $3)
        ON CONFLICT (comment_id, voter_id) DO UPDATE SET vote = EXCLUDED.vote
        """,
        comment_id, voter_id, vote,
    )


async def delete_comment_vote(db: DB, comment_id: UUID, voter_id: UUID) -> None:
    """Oyu geri çeker (kayıt yoksa da hata yok)."""
    await db.execute(
        "DELETE FROM menu_comment_votes WHERE comment_id = $1 AND voter_id = $2",
        comment_id, voter_id,
    )


async def add_report(db: DB, comment_id: UUID, reporter_id: UUID, reason: str) -> bool:
    """Yorumu bildirir. Aynı kullanıcı ikinci kez bildirirse False (sayaç şişmez)."""
    row = await db.fetchrow(
        """
        INSERT INTO menu_comment_reports (comment_id, reporter_id, reason)
        VALUES ($1, $2, $3)
        ON CONFLICT (comment_id, reporter_id) DO NOTHING
        RETURNING report_id
        """,
        comment_id, reporter_id, reason,
    )
    return row is not None


async def list_reports(db: DB, status: str, limit: int, offset: int) -> list[asyncpg.Record]:
    """Moderasyon kuyruğu (internal)."""
    return await db.fetch(
        """
        SELECT r.report_id, r.comment_id, r.reporter_id, r.reason, r.status, r.created_at,
               c.menu_id, c.sender_id, c.comment, c.status AS comment_status
        FROM menu_comment_reports r
        JOIN menu_comments c USING (comment_id)
        WHERE r.status = $1
        ORDER BY r.created_at
        LIMIT $2 OFFSET $3
        """,
        status, limit, offset,
    )


async def resolve_report(pool: asyncpg.Pool, report_id: UUID, karar: str) -> bool:
    """Moderasyon kararı. 'removed' → yorum gizlenir + count_command düşer. İdempotent."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE menu_comment_reports SET status = $2
                WHERE report_id = $1 AND status = 'pending'
                RETURNING comment_id
                """,
                report_id, karar,
            )
            if row is None:
                return False
            if karar != "removed":
                return True
            gizlenen = await conn.fetchrow(
                """
                UPDATE menu_comments SET status = 'removed'
                WHERE comment_id = $1 AND status = 'visible'
                RETURNING menu_id
                """,
                row["comment_id"],
            )
            if gizlenen is not None:
                await conn.execute(
                    "UPDATE menu_stats SET count_command = GREATEST(count_command - 1, 0)"
                    " WHERE menu_id = $1",
                    gizlenen["menu_id"],
                )
    return True


# ---------------------------------------------------------------------------
# #24 — Zam takibi ve bölgesel fiyat endeksi
# ---------------------------------------------------------------------------

async def price_change(db: DB, menu_id: UUID, days: int) -> asyncpg.Record | None:
    """Bir öğenin son `days` gündeki fiyat değişimi.

    Döner: en eski gözlem (pencerenin BAŞINDAKİ fiyat), güncel fiyat, yüzde değişim.
    Pencerede hiç kayıt yoksa None → mobil "zam bilgisi yok" der (uydurmaz).

    Pencerenin başındaki fiyat için önce pencere İÇİNDEKİ en eski `old_price`e bakılır;
    yoksa (o dönemde hiç değişmemişse) pencereden ÖNCEKİ son `new_price` alınır —
    aksi hâlde "3 ayda %0 zam" ile "3 aydır kayıt yok" karışırdı."""
    return await db.fetchrow(
        """
        WITH pencere AS (
            SELECT old_price, new_price, changed_at
            FROM price_history
            WHERE menu_id = $1 AND changed_at > now() - make_interval(days => $2)
            ORDER BY changed_at
        ),
        onceki AS (
            SELECT new_price
            FROM price_history
            WHERE menu_id = $1 AND changed_at <= now() - make_interval(days => $2)
            ORDER BY changed_at DESC LIMIT 1
        )
        SELECT
            COALESCE(
                (SELECT old_price FROM pencere WHERE old_price IS NOT NULL LIMIT 1),
                (SELECT new_price FROM onceki),
                (SELECT new_price FROM pencere LIMIT 1)
            ) AS eski_fiyat,
            (SELECT food_price FROM menu_items WHERE menu_id = $1) AS guncel_fiyat,
            (SELECT count(*) FROM pencere) AS degisim_adet
        """,
        menu_id, days,
    )


async def record_price(db: DB, menu_id: UUID, old_price: float | None, new_price: float) -> None:
    """Fiyat geçmişine satır ekler. Öğe oluşturulurken old_price=None (başlangıç fiyatı).

    Trigger yerine uygulama mantığı: fiyat yalnızca TEK yoldan değişiyor ve gizli yan
    etki yerine görünür kod tercih edildi (bkz. migration başlığı)."""
    await db.execute(
        "INSERT INTO price_history (menu_id, old_price, new_price) VALUES ($1, $2, $3)",
        menu_id, old_price, new_price,
    )


async def regional_price_index(
    db: DB, category_ids: list[int], business_ids: "list[UUID] | None",
) -> asyncpg.Record | None:
    """Bir kategorideki AKTİF öğelerin ortalama/medyan fiyatı (opsiyonel işletme kümesinde).

    ⚠️ İlçe bilgisi business_db'de, fiyat menu_db'de → CROSS-DB JOIN YOK. Çağıran (router)
    önce Business servisinden ilçedeki işletme id'lerini alır, buraya küme olarak verir.
    Bu, curated'daki şehir aggregator deseninin aynısı.

    Medyan da döner: birkaç pahalı öğe ortalamayı yukarı çeker, medyan gerçeği daha iyi anlatır."""
    return await db.fetchrow(
        """
        SELECT count(*) AS adet,
               avg(food_price) AS ortalama,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY food_price) AS medyan,
               min(food_price) AS en_dusuk,
               max(food_price) AS en_yuksek
        FROM menu_items
        WHERE active
          AND category_ids && $1::int[]
          AND ($2::uuid[] IS NULL OR business_id = ANY($2::uuid[]))
        """,
        category_ids, business_ids,
    )


# ---------------------------------------------------------------------------
# #17 — Fotoğrafla arama: kategori + (yakındaki) işletme kümesi
# ---------------------------------------------------------------------------

async def by_category(
    db: DB, category_id: int, business_ids: "list[UUID] | None", limit: int,
    max_price: float | None = None,
) -> list[asyncpg.Record]:
    """Bir YOLO kategorisindeki aktif öğeler, en beğenilen önce.

    business_ids: Business servisinin `internal/business-ids-nearby` ucundan gelir
    (konum orada, kategori burada — cross-DB join yok). None → tüm işletmeler.
    max_price: #33'ün (bütçe modu) altyapısı; şimdiden parametre olarak duruyor."""
    if business_ids is not None and len(business_ids) == 0:
        return []
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS}
        FROM menu_items m JOIN menu_stats s USING (menu_id)
        WHERE m.active
          AND m.category_ids && ARRAY[$1]::int[]
          AND ($2::uuid[] IS NULL OR m.business_id = ANY($2::uuid[]))
          AND ($4::double precision IS NULL OR m.food_price <= $4)
        ORDER BY s.average_star DESC, s.count_star DESC
        LIMIT $3
        """,
        category_id, business_ids, limit, max_price,
    )


async def by_ids(db: DB, menu_ids: list[UUID]) -> list[asyncpg.Record]:
    """Toplu okuma (#5'in N+1 çözümü): id listesiyle SABİT menü satırlarını tek sorguda getirir."""
    if not menu_ids:
        return []
    return await db.fetch(
        f"SELECT {_COLS} FROM menu_items WHERE menu_id = ANY($1::uuid[])",
        menu_ids,
    )


# ---------------------------------------------------------------------------
# #32 — Haftalık fiyat/performans şampiyonları
# ---------------------------------------------------------------------------

async def fp_champions(
    db: DB, business_ids: "list[UUID] | None", limit: int, max_price: float | None = None,
) -> list[asyncpg.Record]:
    """En yüksek fiyat/performanslı aktif öğeler (en az MIN_RATED oy almış).

    curated(best_pp) ile aynı sorgu ailesinden; farkı, sonucun HAFTALIK anahtarla
    cache'lenmesi ve yeni F/P oyu geldiğinde (event → Rating Worker → recompute) cache'in
    düşürülmesi. Listeyi üreten hiçbir ZAMANLAYICI (cron) yok — tazeleme olay güdümlü."""
    if business_ids is not None and len(business_ids) == 0:
        return []
    return await db.fetch(
        f"""
        SELECT {_CURATED_COLS}
        FROM menu_items m JOIN menu_stats s USING (menu_id)
        WHERE m.active AND s.count_price_performance >= {MIN_RATED}
          AND ($1::uuid[] IS NULL OR m.business_id = ANY($1::uuid[]))
          AND ($3::double precision IS NULL OR m.food_price <= $3)
        ORDER BY s.average_price_performance DESC, s.count_price_performance DESC
        LIMIT $2
        """,
        business_ids, limit, max_price,
    )


# ---------------------------------------------------------------------------
# #18 — Hesap silme (KVKK) — menü tarafı
# ---------------------------------------------------------------------------

async def delete_menu_data(pool: asyncpg.Pool, sub_id: UUID, anonim_id: UUID) -> list[UUID]:
    """Bir kimliğin MENÜ tarafındaki izini siler — İDEMPOTENT. Döner: silinen menü id'leri
    (çağıran cache'lerini düşürsün diye).

    İşletme hesabıysa: kendi menü öğeleri SİLİNİR (stats/yorum/oy CASCADE ile gider).
    Kullanıcı hesabıysa: verdiği yıldız/fiyat-performans/oy SİLİNİR, yazdığı yorumlar
    ANONİMLEŞTİRİLİR (silmek menü ortalamalarını geriye dönük bozardı — faz1.md #18).

    Oy verilen öğelerin menu_stats'ı AYNI transaction'da yeniden hesaplanır. Eskiden "bir
    sonraki recompute düzeltir" varsayılıyordu; ama o recompute ancak öğe YENİ bir oy
    alınca tetikleniyor → oy almayan öğede silinen kişinin oyu süresiz ortalamada
    kalıyordu (test raporu 2026-11-24 #0). recompute_stats idempotent, kaynak tablodan üretir."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            etkilenen = {
                r["menu_id"] for r in await conn.fetch(
                    "DELETE FROM menu_stars WHERE sender_id = $1 RETURNING menu_id", sub_id,
                )
            }
            await conn.execute("DELETE FROM oneri_geri_bildirim WHERE user_id = $1", sub_id)   # KVKK
            etkilenen |= {
                r["menu_id"] for r in await conn.fetch(
                    "DELETE FROM price_performance WHERE sender_id = $1 RETURNING menu_id", sub_id,
                )
            }
            await conn.execute("DELETE FROM menu_comment_votes WHERE voter_id = $1", sub_id)
            await conn.execute("DELETE FROM menu_comment_reports WHERE reporter_id = $1", sub_id)
            await conn.execute(
                "UPDATE menu_comments SET sender_id = $2 WHERE sender_id = $1", sub_id, anonim_id,
            )
            rows = await conn.fetch(
                "DELETE FROM menu_items WHERE business_id = $1 RETURNING menu_id", sub_id,
            )
            silinen = {r["menu_id"] for r in rows}
            for mid in etkilenen - silinen:
                await recompute_stats(conn, mid)
    return [r["menu_id"] for r in rows]


# ---------------------------------------------------------------------------
# internal — chatbot artık menu_db'ye DOĞRUDAN bağlanmıyor (mimari denetim bulgusu)
#
# Chatbot servisi `chatbot_ro` ile menu_db'yi salt okur sorguluyordu — bu, database-
# per-service kuralının ihlaliydi (bir servisin verisine başka bir servisin bağlantı
# dizesiyle dokunulması). Aşağıdaki fonksiyonlar chatbot'un eski repository'sindeki
# sorguların TAŞINMIŞ hâli; chatbot bundan sonra bunları HTTP ile (internal token'lı)
# çağıracak. Sorgu mantığı olabildiğince BİREBİR korunur — burada yeniden icat etmek,
# davranışı sessizce değiştirme riski taşırdı.
# ---------------------------------------------------------------------------

# Chatbot'un tek esnek sorgusu için JOIN'li SELECT — menu_stats LEFT JOIN çünkü henüz
# hiç oy almamış öğe de listelenebilmeli (COALESCE ile 0'a düşer).
_INTERNAL_FOOD_SELECT = """
    SELECT m.menu_id, m.business_id, m.food_name, m.food_description,
           m.food_price, m.food_photo_url, m.category_ids, m.active,
           COALESCE(s.average_star, 0)              AS average_star,
           COALESCE(s.count_star, 0)                AS count_star,
           COALESCE(s.average_price_performance, 0) AS average_price_performance,
           COALESCE(s.count_command, 0)             AS count_command
    FROM menu_items m
    LEFT JOIN menu_stats s ON s.menu_id = m.menu_id
"""

# Sıralama adı → SQL. WHITELIST: chatbot'tan (dolayısıyla modelden) gelen bir metin
# asla doğrudan buraya giremez, yalnızca bu sabit sözlükteki ifadeler kullanılır.
_INTERNAL_FOOD_SORT = {
    "cheapest":        "m.food_price ASC",
    "most_expensive":  "m.food_price DESC",
    "top_rated":       "s.average_star DESC NULLS LAST",
    "best_fp":         "s.average_price_performance DESC NULLS LAST",
    "most_commented":  "s.count_command DESC NULLS LAST",
    "new":             "m.created_at DESC",
    "random":          "random()",
}


async def list_foods_internal(
    db: DB,
    *,
    sort: str = "top_rated",
    limit: int = 5,
    category_id: int | None = None,
    business_id: UUID | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    text: str | None = None,
    ids: list[UUID] | None = None,
) -> list[asyncpg.Record]:
    """İÇ UÇ — GET /internal/foods. Chatbot'un TÜM yemek tool'larının dayandığı tek esnek
    sorgu (eskiden chatbot_repo.list_foods + foods_by_ids, İKİ ayrı fonksiyondu).

    ids verilirse ("bu id'leri karşılaştır" senaryosu) diğer filtrelerle BİRLİKTE
    kullanılabilir — chatbot ayrı bir uca gitmediği için karşılaştırma isteği burada
    N+1'e düşmez, tek sorguda döner."""
    args: list = []

    def bagla(deger) -> str:
        args.append(deger)
        return f"${len(args)}"

    kosullar = ["m.active = true"]           # pasif yemek chatbot'a da gösterilmez
    if ids:
        kosullar.append(f"m.menu_id = ANY({bagla(ids)}::uuid[])")
    if category_id:
        kosullar.append(f"m.category_ids @> ARRAY[{bagla(category_id)}]::int[]")
    if business_id:
        kosullar.append(f"m.business_id = {bagla(business_id)}")
    if min_price is not None:
        kosullar.append(f"m.food_price >= {bagla(min_price)}")
    if max_price is not None:
        kosullar.append(f"m.food_price <= {bagla(max_price)}")
    if text:
        # Türkçe harfsiz yazım ("kofte") da bulsun: iki taraf da aynı biçimde sadeleştirilir.
        kosullar.append(f"lower(translate(m.food_name, '{_TR}', '{_SADE}')) LIKE {bagla(f'%{_sadelestir(text)}%')}")

    sql = (
        f"{_INTERNAL_FOOD_SELECT} WHERE {' AND '.join(kosullar)} "
        f"ORDER BY {_INTERNAL_FOOD_SORT.get(sort, _INTERNAL_FOOD_SORT['top_rated'])} "
        f"LIMIT {bagla(limit)}"
    )
    return await db.fetch(sql, *args)


async def category_search(db: DB, name: str | None = None) -> list[asyncpg.Record]:
    """İÇ UÇ — GET /internal/categories. name verilmezse TÜM kategoriler (food_id sırasıyla,
    list_food_categories ile aynı); verilirse KISMİ eşleşenler, en KISA ad önce (chatbot
    'pideler' diyebilir, kısa 'pide' kategorisi ilk sırada gelmeli — chatbot_repo.
    category_by_name'in TAŞINMIŞ hâli, ama tek eşleşme yerine liste döner)."""
    if name:
        return await db.fetch(
            "SELECT food_id, food_name FROM food_categories "
            "WHERE food_name ILIKE $1 ORDER BY length(food_name) LIMIT 10",
            f"%{name.strip()}%",
        )
    return await list_food_categories(db)


async def business_ids_by_category(db: DB, category_id: int, limit: int = 100) -> list[asyncpg.Record]:
    """İÇ UÇ — GET /internal/categories/{id}/business-ids. "Ankara'da pizzacılar" sorusunun
    ilk adımı: işletmelerin kategorisi YOKTUR, kategori menüdeki yemektedir. Bu yüzden
    id'ler önce burada (menu_db) toplanır; chatbot işletmeleri business_db'den ayrıca
    çeker (cross-DB join değil, id listesi taşınır — curated'daki desenin aynısı)."""
    return await db.fetch(
        """
        SELECT DISTINCT business_id
        FROM menu_items
        WHERE active = true AND category_ids @> ARRAY[$1]::int[]
        LIMIT $2
        """,
        category_id, limit,
    )


async def user_taste_profile_internal(db: DB, user_id: UUID) -> dict:
    """İÇ UÇ — GET /internal/users/{id}/taste-profile (#14 kişiselleştirme).
    Kullanıcının damak profili: beğendiği kategoriler + ortalama verdiği puan.
    chatbot_repo.user_taste_profile'ın BİREBİR taşınmış hâli."""
    row = await db.fetchrow(
        """
        SELECT count(*) AS oy,
               round(avg(star_value)::numeric, 2) AS ort
          FROM menu_stars WHERE sender_id = $1
        """,
        user_id,
    )
    kategoriler = await db.fetch(
        """
        SELECT c.food_name AS kategori, count(*) AS kez,
               round(avg(s.star_value)::numeric, 2) AS ort
          FROM menu_stars s
          JOIN menu_items m USING (menu_id)
          CROSS JOIN LATERAL unnest(m.category_ids) AS kid
          JOIN food_categories c ON c.food_id = kid
         WHERE s.sender_id = $1 AND s.star_value >= 4
         GROUP BY c.food_name
         ORDER BY kez DESC, ort DESC
         LIMIT 5
        """,
        user_id,
    )
    return {
        "toplam_oy": int(row["oy"]) if row else 0,
        "ortalama_verilen_puan": float(row["ort"]) if row and row["ort"] is not None else None,
        "begendigi_kategoriler": [dict(k) for k in kategoriler],
    }


async def user_tried_foods_internal(db: DB, user_id: UUID, limit: int = 10) -> list[asyncpg.Record]:
    """İÇ UÇ — GET /internal/users/{id}/tried-foods. Kullanıcının puanladığı yemekler
    (en yüksek puandan başlayarak). chatbot_repo.user_tried_foods'un taşınmış hâli."""
    return await db.fetch(
        """
        SELECT m.menu_id, m.business_id, m.food_name, m.food_price,
               s.star_value AS verdigi_puan
          FROM menu_stars s JOIN menu_items m USING (menu_id)
         WHERE s.sender_id = $1
         ORDER BY s.star_value DESC, s.updated_at DESC
         LIMIT $2
        """,
        user_id, limit,
    )


def _menu_dagilim(labels: list[int]) -> list[int]:
    """Bir yorumun menu_statistic = [kötü, iyi, belirsiz] katkısı — yorum başına en fazla 1'er.

      herhangi bir sorun etiketi (0–5) → kötü +1 (kaç sorun olursa olsun bir kez)
      genel_olumlu (6)                → iyi +1
      belirsiz (7)                    → belirsiz +1, YALNIZ başka etiket yoksa

    Test raporu #5 (2026-11-26): eski Menu_Cronjob mantığı FAZLADAN sorun etiketlerini
    "belirsiz" sayıyordu. NLP artık çok-konulu yorumda tüm şikâyetleri yakaladığı için
    [2,3,5] gibi bir yorum "1 kötü + 2 belirsiz" görünürdü. Yorum karışıksa ("lezzetli ama
    pahalı" → [5,6]) hem kötü hem iyi sayılır — eskisi gibi.

    Not: bu değişiklikten ÖNCE çok-sorunlu sınıflandırılmış bir yorum silinirse, eski kuralla
    eklenen fazladan "belirsiz" düşülmez (0'ın altına inmez; GREATEST korur). Eski eşikte
    (0.5) çok-sorunlu yorum çok nadirdi."""
    sorun = any(0 <= l <= 5 for l in labels)
    olumlu = 6 in labels
    belirsiz = not sorun and not olumlu and 7 in labels
    return [int(sorun), int(olumlu), int(belirsiz)]


async def _menu_istatistik_kaydir(conn, menu_id: UUID, labels: list[int], yon: int) -> None:
    """menu_statistic'i yorumun katkısı kadar `yon` (+1/-1) yönünde, SQL'de atomik kaydırır."""
    fark = [yon * x for x in _menu_dagilim(labels)]
    await conn.execute(
        """
        UPDATE menu_stats
           SET menu_statistic = ARRAY(
                   SELECT GREATEST(COALESCE(menu_statistic[i], 0) + ($2::int[])[i], 0)
                     FROM generate_series(1, 3) AS i ORDER BY i),
               updated_at = now()
         WHERE menu_id = $1
        """,
        menu_id, fark,
    )


async def pasaport(db: DB, user_id: UUID) -> list[asyncpg.Record]:
    """#31 Gastro-pasaport damgaları: 22 kategorinin her biri için kullanıcı o kategoriden bir
    yemeğe puan ya da yorum vermiş mi, kaç kez, ilk ne zaman. Kategori listesi food_categories
    seed'inden (YOLO sınıflarıyla hizalı) — denenmemişler de döner (soluk damga)."""
    return await db.fetch(
        """
        WITH deneme AS (
            SELECT menu_id, created_at FROM menu_stars WHERE sender_id = $1
            UNION ALL
            SELECT menu_id, created_at FROM menu_comments WHERE sender_id = $1
        ),
        kat AS (
            SELECT kid, count(*) AS sayi, min(d.created_at) AS ilk
              FROM deneme d JOIN menu_items m USING (menu_id)
              CROSS JOIN LATERAL unnest(m.category_ids) AS kid
             GROUP BY kid
        )
        SELECT c.food_id, c.food_name, coalesce(k.sayi, 0) AS sayi, k.ilk
          FROM food_categories c LEFT JOIN kat k ON k.kid = c.food_id
         ORDER BY c.food_id
        """,
        user_id,
    )


# --- 2026-12-01 — Menü yorum analizi (ödüllü reklamla açılır) ------------------
# İşletme tarafındaki `businesses_repo.label_trend` ile AYNI etiket sırası (NLP'nin labels[8]'i).
MENU_LABEL_ADLARI = (
    "hijyen", "kurye", "kotu_lezzet", "porsiyon",
    "eksik_urun", "fiyat_problemi", "genel_olumlu", "belirsiz",
)


async def menu_label_trend(db: DB, menu_id: UUID, weeks: int) -> list[asyncpg.Record]:
    """Son `weeks` haftanın HAFTALIK etiket sayıları — işletme analiziyle aynı biçim, menü düzeyinde.

    classified=false yorumlar sayılmaz (etiketi henüz yok); kaldırılmış yorumlar da sayılmaz."""
    secimler = ",\n               ".join(
        f"count(*) FILTER (WHERE {i} = ANY(labels)) AS {ad}"
        for i, ad in enumerate(MENU_LABEL_ADLARI)
    )
    return await db.fetch(
        f"""
        SELECT date_trunc('week', created_at)::date AS hafta,
               count(*) AS yorum_adet,
               {secimler}
        FROM menu_comments
        WHERE menu_id = $1
          AND classified = true
          AND status = 'visible'
          AND created_at > now() - make_interval(weeks => $2)
        GROUP BY 1 ORDER BY 1
        """,
        menu_id, weeks,
    )
