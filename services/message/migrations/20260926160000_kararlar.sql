-- migrate:up
-- Faz 12 — "Nerede yesek?" grup kararı (hafiza/faz12.md).
--
-- Bağımsız karar odası: grup sohbeti YOK. Kuran kişi arkadaşlarını (2–8 kişi, kuran dahil) davet
-- eder; her davetliye birebir sohbette `karar_card` mesajı düşer. Oylama ÇOKLU ONAY: kişi "olur"
-- dediği tüm adayları işaretler; kayıt yoksa "olmaz". En çok onay kazanır, eşitlikte işletmenin
-- görünen puanı yüksek olan (puan business'tan gelir — DB'ler arası JOIN yok).

ALTER TABLE messages DROP CONSTRAINT IF EXISTS messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'business_card', 'menu_card', 'karar_card'));

CREATE TABLE kararlar (
    karar_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kuran_id             UUID NOT NULL,                       -- auth kimliği (cross-db FK yok)
    baslik               TEXT NOT NULL CHECK (char_length(baslik) BETWEEN 1 AND 60),
    zaman                TIMESTAMPTZ NULL,                    -- "ne zaman" (isteğe bağlı)
    bitis_at             TIMESTAMPTZ NOT NULL,                -- oylamanın bitişi
    durum                TEXT NOT NULL DEFAULT 'acik' CHECK (durum IN ('acik', 'kapandi', 'iptal')),
    kazanan_business_id  UUID NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    kapandi_at           TIMESTAMPTZ NULL
);
CREATE INDEX kararlar_kuran ON kararlar (kuran_id, durum);

CREATE TABLE karar_uyeler (
    karar_id     UUID NOT NULL REFERENCES kararlar(karar_id) ON DELETE CASCADE,
    user_id      UUID NOT NULL,
    oy_verdi_at  TIMESTAMPTZ NULL,        -- hiç "olur" demese de oy vermiş sayılır
    PRIMARY KEY (karar_id, user_id)
);
CREATE INDEX karar_uyeler_kullanici ON karar_uyeler (user_id);

CREATE TABLE karar_adaylar (
    karar_id     UUID NOT NULL REFERENCES kararlar(karar_id) ON DELETE CASCADE,
    business_id  UUID NOT NULL,
    ekleyen_id   UUID NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (karar_id, business_id)
);

CREATE TABLE karar_oylar (
    karar_id     UUID NOT NULL,
    business_id  UUID NOT NULL,
    user_id      UUID NOT NULL,
    PRIMARY KEY (karar_id, business_id, user_id),
    FOREIGN KEY (karar_id, business_id) REFERENCES karar_adaylar(karar_id, business_id) ON DELETE CASCADE
);

-- migrate:down
DROP TABLE IF EXISTS karar_oylar;
DROP TABLE IF EXISTS karar_adaylar;
DROP TABLE IF EXISTS karar_uyeler;
DROP TABLE IF EXISTS kararlar;
ALTER TABLE messages DROP CONSTRAINT IF EXISTS messages_kind_check;
ALTER TABLE messages ADD CONSTRAINT messages_kind_check
    CHECK (kind IN ('text', 'business_card', 'menu_card'));
