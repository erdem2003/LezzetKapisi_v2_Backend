-- #6 — Paylasilabilir liste / koleksiyon ("Ankara'da 10 TL'ye kahvalti").
--
-- NEDEN user_db: koleksiyon KULLANICININ verisi — favori (#5) ile ayni gerekce.
-- Icindeki ogeler baska DB'lerdeki isletme/menu id'leri; cross-db FK YOK.
--
-- FAVORIDEN FARKI ve varlik sebebi: BASKASINA GOSTERILEBILIR olmasi. Favori ozeldir,
-- koleksiyon paylasilir — organik yayilmanin tek ucuz yolu.

-- migrate:up
CREATE TABLE collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id      UUID NOT NULL,          -- users.user_id (ayni DB ama FK YOK: kullanici
                                          -- profili silinse de koleksiyon anonim kalabilsin)
    title         TEXT NOT NULL CHECK (length(title) BETWEEN 2 AND 100),
    description   TEXT CHECK (description IS NULL OR length(description) <= 500),
    -- is_public: KIMLIKSIZ erisilebilir mi. Varsayilan FALSE — paylasim, kullanicinin
    -- ACIK karari olmali; "yanlislikla herkese acik" bir gizlilik kazasidir.
    is_public     BOOLEAN NOT NULL DEFAULT false,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE collection_items (
    collection_id UUID NOT NULL REFERENCES collections(collection_id) ON DELETE CASCADE,
    target_type   TEXT NOT NULL CHECK (target_type IN ('business', 'menu')),
    target_id     UUID NOT NULL,          -- baska DB; cross-db FK YOK
    -- position: koleksiyon SIRALI (Beli'nin siralamali listeleri gibi). Favoriden
    -- ikinci farki bu: "en iyiden en kotuye" bir anlam tasiyabiliyor.
    position      INTEGER NOT NULL DEFAULT 0,
    note          TEXT CHECK (note IS NULL OR length(note) <= 280),
    added_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, target_type, target_id)   -- ayni oge iki kez eklenemez
);

CREATE INDEX idx_collections_owner ON collections (owner_id, updated_at DESC);
-- Kesfet: herkese acik koleksiyonlar. Kismi indeks — ozel olanlar yer tutmasin.
CREATE INDEX idx_collections_public ON collections (updated_at DESC) WHERE is_public;
CREATE INDEX idx_collection_items_order ON collection_items (collection_id, position);

-- migrate:down
DROP TABLE IF EXISTS collection_items;
DROP TABLE IF EXISTS collections;
