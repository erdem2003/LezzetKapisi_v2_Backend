-- #11 — Diyet / alerjen etiketleri.
--
-- ⚠️ GUVENLIK NOTU (kodda da tekrarlanir): yanlis etiket ALERJIK KULLANICI ICIN
-- TEHLIKELIDIR. Bu yuzden:
--   · etiketi YALNIZCA isletme girer (LLM cikarimi YOK — "muhtemelen glutensiz"
--     diye bir sey yok, ya kesindir ya degildir),
--   · liste SABIT ve KISITLI (CHECK ile) — serbest metin "gluten-free", "glutensiz",
--     "GLUTENSIZ" gibi uc ayri deger uretir ve filtre sessizce yaniltir.

-- migrate:up
ALTER TABLE menu_items
    ADD COLUMN diet_tags TEXT[] NOT NULL DEFAULT '{}';

-- Kapali sozluk. Yeni etiket eklemek = yeni migration (bilincli surtunme:
-- etiket eklemek bir URUN karari, bir yazim tercihi degil).
ALTER TABLE menu_items ADD CONSTRAINT chk_menu_diet_tags CHECK (
    diet_tags <@ ARRAY[
        'vejetaryen', 'vegan', 'glutensiz', 'laktozsuz',
        'helal', 'aci', 'findik_iceriyor', 'deniz_urunu'
    ]::text[]
);

-- "Vegan yemekler" filtresi: dizide arama GIN ile tek indeksten gelir.
CREATE INDEX idx_menu_diet_tags ON menu_items USING GIN (diet_tags);

-- migrate:down
DROP INDEX IF EXISTS idx_menu_diet_tags;
ALTER TABLE menu_items DROP CONSTRAINT IF EXISTS chk_menu_diet_tags;
ALTER TABLE menu_items DROP COLUMN IF EXISTS diet_tags;
