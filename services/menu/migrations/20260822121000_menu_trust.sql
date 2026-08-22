-- #49 — Menu tarafinda kademeli guven.
--
-- Menu servisi KONUMA ERISEMEZ (database-per-service): businesses.location baska bir
-- veritabaninda. Dogrulama kararini business servisi verir (internal/active-check-in),
-- buraya yalnizca SONUC (kademe + check_in_id) yazilir.
--
-- check_in_id'de FK YOK: hedef satir business_db'de. Cross-database FK mikroservis
-- sinirini ihlal ederdi. Tutarlilik uygulama katmaninda.

-- migrate:up
ALTER TABLE menu_stars
    ADD COLUMN verification_level SMALLINT NOT NULL DEFAULT 0
        CHECK (verification_level BETWEEN 0 AND 2),
    ADD COLUMN check_in_id UUID;

ALTER TABLE menu_comments
    ADD COLUMN verification_level SMALLINT NOT NULL DEFAULT 0
        CHECK (verification_level BETWEEN 0 AND 2),
    ADD COLUMN verified_at_location BOOLEAN NOT NULL DEFAULT false,  -- isletme tarafiyla ayni ad
    ADD COLUMN check_in_id UUID;

ALTER TABLE price_performance
    ADD COLUMN verification_level SMALLINT NOT NULL DEFAULT 0
        CHECK (verification_level BETWEEN 0 AND 2),
    ADD COLUMN check_in_id UUID;

-- Iki takim sayac (business_stats ile ayni gerekce: mevcut alanlarin ANLAMI degismesin)
ALTER TABLE menu_stats
    ADD COLUMN average_star_verified              DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN total_star_verified                DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN count_star_verified                INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN average_price_performance_verified DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN total_price_performance_verified   DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN count_price_performance_verified   INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN count_command_verified             INTEGER NOT NULL DEFAULT 0;

CREATE INDEX idx_menu_stars_verified ON menu_stars (menu_id) WHERE verification_level > 0;
CREATE INDEX idx_menu_comments_trusted
    ON menu_comments (menu_id, verification_level DESC, created_at DESC);

-- #49 KOTA: "bu ziyaretle kac FARKLI menu ogesi dogrulandi". Sayac yerine HANGI ogenin
-- kullanildigi tutulur — cunku menu yildizi upsert: kullanici ayni yemegin puanini
-- degistirirse kota TEKRAR TUKETILMEMELI. DISTINCT menu_id bunu kendiliginden saglar.
CREATE INDEX idx_menu_stars_checkin    ON menu_stars    (check_in_id) WHERE check_in_id IS NOT NULL;
CREATE INDEX idx_menu_comments_checkin ON menu_comments (check_in_id) WHERE check_in_id IS NOT NULL;

-- migrate:down
DROP INDEX IF EXISTS idx_menu_comments_checkin;
DROP INDEX IF EXISTS idx_menu_stars_checkin;
DROP INDEX IF EXISTS idx_menu_comments_trusted;
DROP INDEX IF EXISTS idx_menu_stars_verified;
ALTER TABLE menu_stats
    DROP COLUMN IF EXISTS count_command_verified,
    DROP COLUMN IF EXISTS count_price_performance_verified,
    DROP COLUMN IF EXISTS total_price_performance_verified,
    DROP COLUMN IF EXISTS average_price_performance_verified,
    DROP COLUMN IF EXISTS count_star_verified,
    DROP COLUMN IF EXISTS total_star_verified,
    DROP COLUMN IF EXISTS average_star_verified;
ALTER TABLE price_performance
    DROP COLUMN IF EXISTS check_in_id, DROP COLUMN IF EXISTS verification_level;
ALTER TABLE menu_comments
    DROP COLUMN IF EXISTS check_in_id, DROP COLUMN IF EXISTS verified_at_location,
    DROP COLUMN IF EXISTS verification_level;
ALTER TABLE menu_stars
    DROP COLUMN IF EXISTS check_in_id, DROP COLUMN IF EXISTS verification_level;
