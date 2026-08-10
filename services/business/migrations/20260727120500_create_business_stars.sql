-- İşletme yıldızları (0–5). Kullanıcı başına TEK oy (UNIQUE) → oy değiştirme = upsert.
-- Ortalama BURADA tutulmaz: star.created event'i → Rating Worker → businesses.average_star
-- (idempotent yeniden hesap). v1'deki calculate bayrağına gerek yok.

-- migrate:up

CREATE TABLE business_stars (
    star_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id   UUID NOT NULL,                            -- users.user_id (başka DB); cross-db FK YOK
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    star_value  DOUBLE PRECISION NOT NULL CHECK (star_value BETWEEN 0 AND 5),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),        -- oy değiştirildiğinde (upsert) güncellenir
    UNIQUE (sender_id, business_id)                        -- bir kullanıcı bir işletmeye tek oy
);

CREATE INDEX idx_business_stars_business ON business_stars (business_id);  -- ortalama hesabı (AVG) için

-- migrate:down

DROP TABLE IF EXISTS business_stars;
