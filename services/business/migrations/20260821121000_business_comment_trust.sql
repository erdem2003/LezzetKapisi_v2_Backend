-- #2 · #3 · #12 · #23 — yorumun etrafındaki "güven katmanı" (tek migration).
--
-- Dördü de business_comments'in ETRAFINDA döndüğü ve aynı sorgularda birlikte
-- okunduğu için tek dosyada toplandı; ayrı ayrı uygulanacak bir şey yok.
--
-- MİKROSERVİS SINIRI (jüri sorusu): oylar ve bildirimler NEDEN user_db'de değil?
--   Çünkü sayaç YORUMLA BİRLİKTE okunuyor: her yorum listesi "kaç faydalı oyu var"
--   bilgisini de döndürüyor. user_db'de olsaydı her liste cross-DB birleştirme
--   isterdi. Favori (#5) tam TERSİ gerekçeyle user_db'de: o veri KULLANICIYLA
--   birlikte okunuyor. Kural tek cümle: **veri, birlikte okunduğu yerde durur.**

-- migrate:up

-- === #2 — Yararlılık oyu ===================================================
-- vote ∈ {-1, +1}; PK (comment_id, voter_id) → kullanıcı başına TEK oy (upsert ile
-- fikir değiştirilebilir). Yıldız/fiyat-performanstaki "tek oy" deseninin aynısı.
CREATE TABLE business_comment_votes (
    comment_id UUID NOT NULL REFERENCES business_comments(comment_id) ON DELETE CASCADE,
    voter_id   UUID NOT NULL,                       -- users.user_id (başka DB); cross-db FK YOK
    vote       SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, voter_id)
);

-- "kendi oyum ne?" sorgusu + kullanıcının oy geçmişi için.
CREATE INDEX idx_business_comment_votes_voter ON business_comment_votes (voter_id);

-- === #3 — Bildirme / moderasyon ============================================
-- UNIQUE(comment_id, reporter_id): aynı kullanıcı aynı yorumu bir kez bildirir
-- (tekrar bildirerek sayacı şişiremez).
CREATE TABLE business_comment_reports (
    report_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    comment_id  UUID NOT NULL REFERENCES business_comments(comment_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'reviewed', 'removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (comment_id, reporter_id)
);

-- Moderasyon kuyruğu: "bekleyen bildirimler" (kısmi index — kuyruk küçük kalır).
CREATE INDEX idx_business_reports_pending
    ON business_comment_reports (created_at) WHERE status = 'pending';

-- Yorumun görünürlüğü. Moderasyon 'removed' yaparsa liste uçları eler.
-- Sert silme YOK: sayaçlar ve geçmiş bozulmasın (menü öğesindeki active=false deseni).
ALTER TABLE business_comments
    ADD COLUMN status TEXT NOT NULL DEFAULT 'visible'
        CHECK (status IN ('visible', 'removed'));

-- === #12 — İşletmenin yoruma cevabı ========================================
-- Ayrı tablo değil çünkü 1:1 ve yorumla birlikte okunuyor (aynı gerekçe zinciri).
ALTER TABLE business_comments
    ADD COLUMN reply       TEXT,
    ADD COLUMN replied_at  TIMESTAMPTZ;

-- === #23 — Konumla doğrulanmış yorum ("yerinde yazıldı") ===================
-- Yorum gönderilirken cihaz konumu işletmenin 150 m yakınındaysa true olur
-- (ST_DWithin ile uçta hesaplanır; istemcinin gönderdiği bayrağa GÜVENİLMEZ).
-- Rozet "kanıt" değil "işaret"tir: konum taklit edilebilir.
ALTER TABLE business_comments
    ADD COLUMN verified_at_location BOOLEAN NOT NULL DEFAULT false;

-- sort=trusted: doğrulanmışlar önce, sonra tarih.
CREATE INDEX idx_business_comments_trusted
    ON business_comments (business_id, verified_at_location DESC, created_at DESC);

-- migrate:down

DROP INDEX IF EXISTS idx_business_comments_trusted;
ALTER TABLE business_comments
    DROP COLUMN IF EXISTS verified_at_location,
    DROP COLUMN IF EXISTS replied_at,
    DROP COLUMN IF EXISTS reply,
    DROP COLUMN IF EXISTS status;
DROP TABLE IF EXISTS business_comment_reports;
DROP TABLE IF EXISTS business_comment_votes;
