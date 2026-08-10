-- Business servisi — business_stats: businesses ile 1:1, OYNAK istatistik sayaçları.
-- Ayrı tutulur çünkü çok sık değişir (her yıldız/yorum/tık/NLP etiketinde) → businesses
-- (sabit, cache'lenen) satırını kirletmesin. menu_items ↔ menu_stats deseninin aynısı.
--
-- business_id hem PK hem FK (1:1). Profil oluşturulunca burada da bir satır açılır
-- (create_business tek transaction'da). İşletme silinirse CASCADE ile bu da gider.
-- Güncelleyenler: Rating Worker (yıldız), uygulama mantığı (yorum/tık), NLP Worker (labels).

-- migrate:up

CREATE TABLE business_stats (
    business_id     UUID PRIMARY KEY REFERENCES businesses(business_id) ON DELETE CASCADE,
    average_star    DOUBLE PRECISION NOT NULL DEFAULT 0,   -- Rating Worker günceller (event-driven)
    total_star      DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_star      INTEGER NOT NULL DEFAULT 0,
    count_comments  INTEGER NOT NULL DEFAULT 0,            -- yorum ekle/sil'de uygulama mantığı ±1
    count_clicks    INTEGER NOT NULL DEFAULT 0,            -- detay görüntülemede +1 (cache'siz kalması sebebi)
    -- labels[8]: hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz
    labels          INTEGER[] NOT NULL DEFAULT '{0,0,0,0,0,0,0,0}',   -- NLP Worker doldurur
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()     -- son yeniden hesap zamanı
);

-- migrate:down

DROP TABLE IF EXISTS business_stats;
