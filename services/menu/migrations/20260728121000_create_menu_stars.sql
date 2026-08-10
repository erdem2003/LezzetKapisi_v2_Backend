-- Menu servisi — menu_stars: yemek yıldızları (0–5). Kullanıcı başına TEK oy (UNIQUE) → upsert.
-- Ortalama BURADA tutulmaz: star.created event'i → Rating Worker → menu_items.average_star.

-- migrate:up

CREATE TABLE menu_stars (
    star_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id   UUID NOT NULL,                            -- users.user_id (başka DB); cross-db FK YOK
    menu_id     UUID NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    star_value  DOUBLE PRECISION NOT NULL CHECK (star_value BETWEEN 0 AND 5),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),        -- oy değiştirilince (upsert) güncellenir
    UNIQUE (sender_id, menu_id)                            -- bir kullanıcı bir yemeğe tek oy
);

CREATE INDEX idx_menu_stars_menu ON menu_stars (menu_id);  -- ortalama hesabı için

-- migrate:down

DROP TABLE IF EXISTS menu_stars;
