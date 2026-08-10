-- Business servisi — işletme profili (SABİT veri). v1 Firestore "Business" koleksiyonunun
-- PostgreSQL karşılığı (bkz. veri_modeli.md). ORM yok; ham SQL. Uygulama: dbmate (up/down blokları).
--
-- NOT: business_id = credentials.id (auth_db) ile AYNI subject id'dir ama CROSS-DB
-- foreign key YOKTUR — database-per-service ilkesi (Auth ayrı DB'de). Kimlik ilişkisi
-- uygulama/JWT (sub) düzeyinde kurulur, DB düzeyinde değil.
--
-- SABİT ↔ OYNAK AYRIMI (menu_items ↔ menu_stats deseninin aynısı):
-- Bu tablo YALNIZCA neredeyse hiç değişmeyen profil verisini tutar → CACHE'lenebilir
-- (business:profile:{id}, PATCH'te invalidate). Sık değişen sayaçlar (yıldız/yorum/tık/labels)
-- AYRI business_stats tablosunda → cache'lenmez, her istekte taze bindirilir. Böylece her yorum/
-- tık cache'i bayatlatmaz.

-- migrate:up

-- Konum (yakınımdaki) sorguları için PostGIS. business_db init'inde etkinleştirildi;
-- migration tek başına da çalışabilsin diye idempotent olarak burada da isteniyor.
CREATE EXTENSION IF NOT EXISTS postgis;
-- comments/stars id'leri için gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE businesses (
    business_id          UUID PRIMARY KEY,                     -- = credentials.id (auth_db); cross-db FK YOK
    business_name        TEXT NOT NULL,
    business_name_lower  TEXT NOT NULL,                        -- arama için küçük harf kopya (index'li)
    description          TEXT,
    city                 TEXT NOT NULL,                        -- plaka kodu ("06"); kaba filtre
    district             TEXT,                                 -- ilçe adı ("Çankaya")
    address              TEXT,                                 -- açık adres (metin)
    latitude             DOUBLE PRECISION,                     -- enlem (haritadan)
    longitude            DOUBLE PRECISION,                     -- boylam
    location             geography(Point, 4326),               -- ST_MakePoint(lng,lat)::geography; yakınlık sorguları
    profile_photo        TEXT,                                 -- Media Service (GCS) URL'i
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
    -- Oynak sayaçlar (average_star/count_*/labels) BURADA DEĞİL → business_stats (1:1).
);

CREATE INDEX idx_business_name_lower ON businesses (business_name_lower);  -- isimle arama
CREATE INDEX idx_business_city       ON businesses (city);                 -- ile göre liste
CREATE INDEX idx_business_location   ON businesses USING GIST (location);  -- ST_DWithin / yakınımdaki

-- migrate:down

DROP TABLE IF EXISTS businesses;
