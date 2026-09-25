-- Faz 9 — admin paneli: denetim kaydı, hesap askıya alma, kayıt IP özeti, uyarı kararları.
--
-- admin_denetim: kim, neyi, ne zaman karara bağladı. Satırları audit worker yazar
-- (stream:audit → /auth/internal/denetim); kayit_id istemcide üretilir → çift teslimde tek satır.
--
-- credentials.askiya_bitis: NULL = aktif; gelecekte bir an = o ana kadar askıda;
-- 9999-12-31 = kalıcı. askiya_sebebi kullanıcıya gösterilir (neden giremediğini bilsin).
--
-- kayit_ip_hash: KVKK — IP DÜZ saklanmaz, HMAC(IP_HASH_SECRET, ip). Yalnız "aynı adresten
-- çok hesap" uyarısı için; 30 günden eski değerler kayıt yolunda tembel olarak NULL'lanır
-- (cronjob yok, proje kuralı).
--
-- admin_uyari_karar: uyarılar anlık hesaplanır (tablo yok); yalnız "incelendi / yok say"
-- kararı saklanır ki aynı uyarı listede tekrar görünmesin.

-- migrate:up
CREATE TABLE admin_denetim (
    kayit_id    UUID PRIMARY KEY,
    admin_id    UUID NOT NULL,
    islem       TEXT NOT NULL,
    hedef_tur   TEXT NOT NULL,
    hedef_id    TEXT NOT NULL,
    ayrinti     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_admin_denetim_zaman ON admin_denetim (created_at DESC);
CREATE INDEX idx_admin_denetim_hedef ON admin_denetim (hedef_id, created_at DESC);
-- İçerik kararlarında (yorum/mesaj şikâyeti) hedef rapordur; içeriğin yazarı ayrıntıda.
-- Kullanıcı detayındaki "Geçmiş" bu ifadeyle de arar.
CREATE INDEX idx_admin_denetim_kullanici ON admin_denetim ((ayrinti->>'kullanici_id'), created_at DESC)
    WHERE ayrinti ? 'kullanici_id';

ALTER TABLE credentials
    ADD COLUMN askiya_bitis  TIMESTAMPTZ NULL,
    ADD COLUMN askiya_sebebi TEXT NULL,
    ADD COLUMN kayit_ip_hash TEXT NULL,
    ADD COLUMN kayit_ip_at   TIMESTAMPTZ NULL;
CREATE INDEX idx_credentials_ip_hash ON credentials (kayit_ip_hash, kayit_ip_at)
    WHERE kayit_ip_hash IS NOT NULL;

CREATE TABLE admin_uyari_karar (
    anahtar     TEXT PRIMARY KEY,
    karar       TEXT NOT NULL CHECK (karar IN ('incelendi', 'yok_say')),
    admin_id    UUID NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE IF EXISTS admin_uyari_karar;
DROP INDEX IF EXISTS idx_credentials_ip_hash;
ALTER TABLE credentials
    DROP COLUMN IF EXISTS askiya_bitis,
    DROP COLUMN IF EXISTS askiya_sebebi,
    DROP COLUMN IF EXISTS kayit_ip_hash,
    DROP COLUMN IF EXISTS kayit_ip_at;
DROP TABLE IF EXISTS admin_denetim;
