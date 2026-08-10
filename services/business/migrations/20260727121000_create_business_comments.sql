-- İşletme yorumları. Yazılırken classified=false; comment.created event'i → NLP Worker
-- BERT ile labels[]'i doldurur ve classified=true yapar. Yorum silinince ilgili
-- businesses.labels sayaçları düşürülür ve count_comments azaltılır (uygulama mantığı).

-- migrate:up

CREATE TABLE business_comments (
    comment_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id   UUID NOT NULL,                            -- users.user_id (başka DB); cross-db FK YOK
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    comment     TEXT NOT NULL,
    labels      INTEGER[],                                -- NLP sonrası dolar (başta NULL)
    classified  BOOLEAN NOT NULL DEFAULT false,           -- NLP'den geçti mi?
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_business_comments_business ON business_comments (business_id);   -- işletmenin yorumları
-- Henüz sınıflandırılmamışları hızlı bulmak için kısmi index (NLP Worker'ın işi):
CREATE INDEX idx_business_comments_unclassified
    ON business_comments (business_id) WHERE classified = false;

-- migrate:down

DROP TABLE IF EXISTS business_comments;
