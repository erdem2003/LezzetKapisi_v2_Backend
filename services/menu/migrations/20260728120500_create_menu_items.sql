-- Menu servisi — menu_items: bir işletmenin menü öğeleri (SABİT veri).
-- business_id = Business Service'e ait subject id (cross-db FK YOK; JWT sub ile eşleşir).
-- category_ids: YOLO'dan gelen food_categories.food_id listesi (dizi; element-FK yok).
--
-- ÖNEMLİ: Oynak istatistik sayaçları (yıldız/fiyat-perf/yorum) BURADA DEĞİL → ayrı
-- menu_stats tablosunda. Böylece menü satırı yalnızca işletme DÜZENLEYİNCE değişir
-- (nadir) → menü rahatça CACHE'lenir; kullanıcı oyları bu satırı hiç yazmaz.

-- migrate:up

-- gen_random_uuid() için (Postgres 13+ ile gelir; eskide pgcrypto sağlar)
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE menu_items (
    menu_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id      UUID NOT NULL,                        -- = businesses.business_id (başka DB)
    food_name        TEXT NOT NULL,
    food_description TEXT,
    food_price       DOUBLE PRECISION NOT NULL DEFAULT 0,  -- işletme düzenler (nadir)
    food_photo_url   TEXT,                                 -- Media (GCS) URL'i
    category_ids     INTEGER[] NOT NULL DEFAULT '{}',      -- food_categories.food_id listesi (YOLO)
    active           BOOLEAN NOT NULL DEFAULT true,        -- pasif = menüde gizli (soft delete)
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()    -- işletme düzenleyince → cache invalidasyonu
);

CREATE INDEX idx_menu_business ON menu_items (business_id);   -- işletmenin menüsü (en sık sorgu)
CREATE INDEX idx_menu_active   ON menu_items (active);        -- aktif öğeler

-- migrate:down

DROP TABLE IF EXISTS menu_items;
