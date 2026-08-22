-- #46 — Konum check-in'i: "buradayim" kaydi. Dogrulanmis degerlendirmenin TEK kaniti.
--
-- NEDEN AYRI TABLO (business_comments'e sutun degil): bir check-in TEK BASINA bir olaydir
-- ve BIRDEN COK degerlendirmeyi yetkilendirir — isletme yildizi + isletme yorumu +
-- N adet menu ogesi. Yoruma gomulseydi menu servisi onu hic goremezdi.
--
-- NEDEN business_db: check-in olusturmak PostGIS mesafe olcumu ister ve
-- businesses.location + GIST indeksi yalnizca burada. Ayrica isletme yorumu yazilirken
-- dogrulama AYNI sorguda yapiliyor. user_db'de olsaydi her yorum yazimi aga cikardi.
-- (Favori user_db'de cunku kullaniciyla okunur; check-in ISLETMEYLE okunur.)

-- migrate:up
CREATE TABLE check_ins (
    check_in_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL,                       -- users.user_id (baska DB); cross-db FK YOK
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,

    -- 1 = yalniz konum, 2 = QR + konum. 0 (dogrulanmamis) BURADA OLMAZ:
    -- check-in satirinin varligi zaten en az bir kanit demektir.
    level       SMALLINT NOT NULL CHECK (level IN (1, 2)),

    -- Kanit izi: istemcinin IDDIA ettigi degil, sunucunun OLCTUGU mesafe.
    latitude    DOUBLE PRECISION NOT NULL CHECK (latitude  BETWEEN  -90 AND  90),
    longitude   DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    distance_m  DOUBLE PRECISION NOT NULL CHECK (distance_m >= 0),
    accuracy_m  DOUBLE PRECISION,                    -- cihazin bildirdigi GPS hata payi

    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- NEDEN PENCERE SUTUNDA, SORGUDA DEGIL: "created_at > now() - interval '24 hours'"
    -- biciminde hesaplansaydi, ayar 24 -> 6 saate cekildigi an DUN check-in yapmis
    -- kullanicilarin hakki GERIYE DONUK iptal olurdu. Sutunda tutulunca her satir,
    -- olusturuldugu andaki kurala tabi kalir — sozlesme dondurulmus olur.
    usable_from TIMESTAMPTZ NOT NULL,                -- created_at + bekleme suresi (#49)
    expires_at  TIMESTAMPTZ NOT NULL,                -- created_at + dogrulama penceresi

    CHECK (expires_at > created_at),
    CHECK (usable_from <= expires_at)
);

-- SICAK SORGU: "bu kullanicinin bu isletmede AKTIF check-in'i var mi".
-- Kismi indeks KURULAMAZ (now() immutable degil) -> uc kolonlu bilesik indeks.
CREATE INDEX idx_check_ins_active
    ON check_ins (user_id, business_id, expires_at DESC);

-- Isletme paneli (#12): "bugun kac ziyaret dogrulandi".
CREATE INDEX idx_check_ins_business
    ON check_ins (business_id, created_at DESC);

-- Yorumun arkasindaki ziyaret: denetim izi + menu kotasi (#49).
-- ON DELETE SET NULL: check-in silinse bile yorum ve rozeti KALIR.
ALTER TABLE business_comments
    ADD COLUMN check_in_id UUID REFERENCES check_ins(check_in_id) ON DELETE SET NULL;

-- migrate:down
ALTER TABLE business_comments DROP COLUMN IF EXISTS check_in_id;
DROP TABLE IF EXISTS check_ins;
