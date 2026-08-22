-- #48 — Yildizda kademeli guven: dogrulanmamis oy PUANA SAYILMAZ.
--
-- Bugune kadar #23 yalnizca YORUMDA rozet veriyordu. Ama isletmenin yildiz ortalamasi
-- yorumlardan degil AYRI business_stars tablosundan geliyor — yani rozet, asil manipule
-- edilen seyi hic korumuyordu. Bu migration o acigi kapatir.

-- migrate:up

-- verification_level KAYNAK SATIRDA tutulur (business_stats'ta degil): recompute
-- idempotent kalabilmek icin sayaci HAM VERIDEN yeniden uretebilmeli.
--   0 = dogrulanmamis (puana SAYILMAZ)
--   1 = konum        (sayilir)
--   2 = QR + konum   (sayilir, guclu rozet)
-- Tek sirali sutun, iki boolean yerine: "> 0" = sayilir mi, "DESC" = siralama.
-- Ucuncu kademe (or. fis/adisyon) eklenirse sema hic degismez.
ALTER TABLE business_stars
    ADD COLUMN verification_level SMALLINT NOT NULL DEFAULT 0
        CHECK (verification_level BETWEEN 0 AND 2),
    ADD COLUMN check_in_id UUID REFERENCES check_ins(check_in_id) ON DELETE SET NULL;

ALTER TABLE business_comments
    ADD COLUMN verification_level SMALLINT NOT NULL DEFAULT 0
        CHECK (verification_level BETWEEN 0 AND 2);

-- #23 GERIYE UYUM: mevcut verified_at_location sutunu KALDIRILMADI, kademeye tasindi.
-- true olanlar kademe 1 (konum) olur — dogru, cunku o gun QR yoktu.
UPDATE business_comments SET verification_level = 1 WHERE verified_at_location;

-- Dogrulanmis ortalama yalniz bu satirlari tarar; kismi indeks kucuk kalir.
CREATE INDEX idx_business_stars_verified
    ON business_stars (business_id) WHERE verification_level > 0;

-- IKI TAKIM SAYAC. average_star'in ANLAMI DEGISMEZ (tum oylar) — ustune yazilsaydi
-- chatbot RAG'i, curated top_rated rafi ve #12 paneli sessizce baska bir sayi okurdu.
-- Hangisinin GOSTERILECEGINE router karar verir (esik kurali, _guven_bindir).
ALTER TABLE business_stats
    ADD COLUMN average_star_verified   DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN total_star_verified     DOUBLE PRECISION NOT NULL DEFAULT 0,
    ADD COLUMN count_star_verified     INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN count_comments_verified INTEGER NOT NULL DEFAULT 0;

-- MEVCUT VERIYE DOKUNULMADI (bilincli): tum eski oylar verification_level = 0 kalir.
-- Toptan "true" yazmak veriyi TAHRIF ederdi ve geri alinamazdi. Eski ortalamalar
-- kaybolmuyor: average_star aynen duruyor, router esik altinda onu "dogrulanmamis"
-- etiketiyle gosteriyor.

-- migrate:down
ALTER TABLE business_stats
    DROP COLUMN IF EXISTS count_comments_verified,
    DROP COLUMN IF EXISTS count_star_verified,
    DROP COLUMN IF EXISTS total_star_verified,
    DROP COLUMN IF EXISTS average_star_verified;
DROP INDEX IF EXISTS idx_business_stars_verified;
ALTER TABLE business_comments DROP COLUMN IF EXISTS verification_level;
ALTER TABLE business_stars
    DROP COLUMN IF EXISTS check_in_id,
    DROP COLUMN IF EXISTS verification_level;
