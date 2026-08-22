-- #1 — Zengin işletme profili: telefon, web, fiyat segmenti, çalışma saatleri, olanaklar.
--
-- NEDEN businesses TABLOSUNA (ayrı tabloya değil):
--   Bu alanlar profil ile BİRLİKTE okunur ve neredeyse hiç değişmez → `businesses`
--   zaten "SABİT profil" tablosu ve cache'leniyor (business:profile:{id}, PATCH'te
--   invalidate). Ayrı tabloya koymak her profil okumasına bir JOIN eklerdi.
--
-- NEDEN opening_hours JSONB (7 satırlık yan tablo değil):
--   Bir günde BİRDEN ÇOK aralık olabiliyor (öğle arası kapanan esnaf lokantası:
--   09:00-14:00 ve 16:00-22:00). Yan tablo bunu çözer ama her okumada join getirir;
--   veri profil ile birlikte okunuyor ve cache'leniyor → tek satırda kalması doğru.
--   Biçim: {"1":[["09:00","22:00"]], "2":[], ...}  1=Pazartesi ... 7=Pazar
--   (ISO gün numarası; SQL tarafında to_char(now(), 'ID') ile eşleşir → open_now filtresi).
--
-- price_level: 1..4 (₺, ₺₺, ₺₺₺, ₺₺₺₺). Fiyat/performans ekseniyle eş çalışır:
--   "₺₺ segmentinde F/P puanı 9.1" çıplak "9.1"den anlamlıdır.
-- amenities: serbest etiket dizisi ("wifi", "otopark", "kredi_karti"...). Referans
--   tablo YOK — küçük, sabit ve yalnızca gösterim/filtre amaçlı; GIN index'i yeter.

-- migrate:up

ALTER TABLE businesses
    ADD COLUMN phone         TEXT,
    ADD COLUMN website       TEXT,
    ADD COLUMN price_level   SMALLINT CHECK (price_level BETWEEN 1 AND 4),
    ADD COLUMN opening_hours JSONB,
    ADD COLUMN amenities     TEXT[] NOT NULL DEFAULT '{}';

-- "olanağı olanlar" filtresi: TEXT[] üzerinde && / @> operatörleri GIN ister.
CREATE INDEX idx_business_amenities ON businesses USING GIN (amenities);
-- ?price_level=2 filtresi (kısmi: değeri girilmemiş işletmeler index'e girmez).
CREATE INDEX idx_business_price_level ON businesses (price_level) WHERE price_level IS NOT NULL;

-- migrate:down

DROP INDEX IF EXISTS idx_business_price_level;
DROP INDEX IF EXISTS idx_business_amenities;
ALTER TABLE businesses
    DROP COLUMN IF EXISTS amenities,
    DROP COLUMN IF EXISTS opening_hours,
    DROP COLUMN IF EXISTS price_level,
    DROP COLUMN IF EXISTS website,
    DROP COLUMN IF EXISTS phone;
