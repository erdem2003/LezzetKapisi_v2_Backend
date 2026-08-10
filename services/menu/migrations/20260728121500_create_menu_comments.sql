-- Menu servisi — menu_comments: yemek yorumları.
-- Yazılırken classified=false; comment.created event'i → NLP Worker BERT ile labels'ı doldurur
-- ve classified=true yapar. menu_items.menu_statistic sayaçları uygulama mantığıyla güncellenir.

-- migrate:up

CREATE TABLE menu_comments (
    comment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id  UUID NOT NULL,                            -- users.user_id (başka DB); cross-db FK YOK
    menu_id    UUID NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    comment    TEXT NOT NULL,
    labels     INTEGER[],                                 -- NLP sonrası dolar (başta NULL)
    classified BOOLEAN NOT NULL DEFAULT false,            -- NLP'den geçti mi?
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_menu_comments_menu ON menu_comments (menu_id);   -- yemeğin yorumları
-- Henüz sınıflandırılmamışları hızlı bul (NLP Worker'ın işi):
CREATE INDEX idx_menu_comments_unclassified
    ON menu_comments (menu_id) WHERE classified = false;

-- migrate:down

DROP TABLE IF EXISTS menu_comments;
