-- Menu servisi — menu_stats: menu_items ile 1:1, OYNAK istatistik sayaçları.
-- Ayrı tutulur çünkü çok sık değişir (her yıldız/fiyat-perf/yorumda) → menu_items
-- (sabit, cache'lenen) satırını kirletmesin. Bu tabloyu Rating/NLP Worker günceller.
--
-- menu_id hem PK hem FK (1:1). Menü öğesi oluşturulunca burada da bir satır açılır
-- (uygulama mantığı / worker upsert). Menü silinince CASCADE ile bu da gider.

-- migrate:up

CREATE TABLE menu_stats (
    menu_id                    UUID PRIMARY KEY REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    average_star               DOUBLE PRECISION NOT NULL DEFAULT 0,   -- Rating Worker günceller
    total_star                 DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_star                 INTEGER NOT NULL DEFAULT 0,
    average_price_performance  DOUBLE PRECISION NOT NULL DEFAULT 0,   -- 0–10; Rating Worker
    total_price_performance    DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_price_performance    INTEGER NOT NULL DEFAULT 0,
    count_command              INTEGER NOT NULL DEFAULT 0,            -- yorum sayısı
    -- menu_statistic[3]: [olumlu, fiyat_problemi, belirsiz] — NLP Worker günceller
    menu_statistic             INTEGER[] NOT NULL DEFAULT '{0,0,0}',
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT now()     -- son yeniden hesap zamanı
);

-- migrate:down

DROP TABLE IF EXISTS menu_stats;
