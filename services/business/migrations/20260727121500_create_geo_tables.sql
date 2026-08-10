-- Coğrafi referans: 81 il (cities) + ilçeler (districts). Statik/az değişen veri →
-- Business Service /geo/* uçlarıyla sunulur, Redis'te uzun TTL ile cache'lenir.
--
-- businesses.city (plaka) ve businesses.district (ilçe adı) bu tablolarla HİZALIDIR
-- ama businesses'tan buraya ZORUNLU FK KONMAZ (gevşek bağ): işletmenin serbest metin
-- girebilmesi ve geo referansının bağımsız güncellenebilmesi için. districts→cities
-- ilişkisi ise gerçek FK'dır (cascading il→ilçe).

-- migrate:up

CREATE TABLE cities (
    plate     TEXT PRIMARY KEY,       -- "06", "34", ...
    city_name TEXT NOT NULL           -- "Ankara", "İstanbul", ...
);

CREATE TABLE districts (
    district_id   SERIAL PRIMARY KEY,
    city_plate    TEXT NOT NULL REFERENCES cities(plate) ON DELETE CASCADE,   -- "06"
    district_name TEXT NOT NULL                                               -- "Çankaya"
);

CREATE INDEX idx_districts_city ON districts (city_plate);   -- il seçilince o ilin ilçeleri

-- migrate:down

DROP TABLE IF EXISTS districts;
DROP TABLE IF EXISTS cities;
