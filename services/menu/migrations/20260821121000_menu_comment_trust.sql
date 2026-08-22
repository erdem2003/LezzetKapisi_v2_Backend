-- #2 · #3 — güven katmanının menü tarafı (business_db'deki ikizinin aynısı).
--
-- İki DB'de PARALEL tablolar var; ortak bir "yorumlar servisi" AÇILMADI çünkü
-- yorum, ait olduğu varlıkla (işletme / menü öğesi) birlikte okunuyor ve birlikte
-- silinip birlikte sayılıyor. Ortak servis, her yorum listesini iki servis arası
-- çağrıya çevirirdi — mikroservis sınırını doğru yerden değil, kolay yerden çizmek olurdu.

-- migrate:up

-- === #2 — Yararlılık oyu ===================================================
CREATE TABLE menu_comment_votes (
    comment_id UUID NOT NULL REFERENCES menu_comments(comment_id) ON DELETE CASCADE,
    voter_id   UUID NOT NULL,
    vote       SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, voter_id)
);

CREATE INDEX idx_menu_comment_votes_voter ON menu_comment_votes (voter_id);

-- === #3 — Bildirme / moderasyon ============================================
CREATE TABLE menu_comment_reports (
    report_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    comment_id  UUID NOT NULL REFERENCES menu_comments(comment_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'reviewed', 'removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (comment_id, reporter_id)
);

CREATE INDEX idx_menu_reports_pending
    ON menu_comment_reports (created_at) WHERE status = 'pending';

ALTER TABLE menu_comments
    ADD COLUMN status TEXT NOT NULL DEFAULT 'visible'
        CHECK (status IN ('visible', 'removed'));

-- migrate:down

ALTER TABLE menu_comments DROP COLUMN IF EXISTS status;
DROP TABLE IF EXISTS menu_comment_reports;
DROP TABLE IF EXISTS menu_comment_votes;
