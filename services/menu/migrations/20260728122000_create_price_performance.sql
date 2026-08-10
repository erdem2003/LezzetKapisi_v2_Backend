-- Menu servisi — price_performance: yemeğin fiyat/performans oyu (0–10).
-- Kullanıcı başına TEK oy (UNIQUE) → upsert. Ortalama BURADA tutulmaz:
-- price.created event'i → Rating Worker → menu_items.average_price_performance.

-- migrate:up

CREATE TABLE price_performance (
    price_performance_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id               UUID NOT NULL,                            -- users.user_id (başka DB); FK YOK
    menu_id                 UUID NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    price_performance_value DOUBLE PRECISION NOT NULL CHECK (price_performance_value BETWEEN 0 AND 10),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),        -- oy değiştirilince güncellenir
    UNIQUE (sender_id, menu_id)                                       -- bir kullanıcı bir yemeğe tek oy
);

CREATE INDEX idx_price_perf_menu ON price_performance (menu_id);      -- ortalama hesabı için

-- migrate:down

DROP TABLE IF EXISTS price_performance;
