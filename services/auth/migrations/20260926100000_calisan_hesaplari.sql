-- Faz 10 — işletme çalışan hesapları.
--
-- Çalışan kimliği de credentials'ta (tek kimlik tablosu; login/refresh/askı akışları aynen
-- çalışsın). role='employee' YALNIZ iç uçtan oluşturulur (/auth/internal/calisan) — kayıt
-- formundan asla (admin rolüyle aynı ilke, 20260917090000_add_admin_role.sql).
--
-- isletme_id: çalışanın bağlı olduğu işletmenin credentials.id'si. AYNI veritabanında
-- olduğu için gerçek FK kurulabiliyor: işletme hesabı silinince çalışanları da CASCADE ile
-- gider (refresh token'ları da onların CASCADE'iyle).
--
-- sifre_degismeli: işletme geçici şifre verir; çalışan ilk girişte değiştirmeden işletme
-- uçlarını kullanamaz (token'daki `sd` claim'i, business tarafı reddeder).

-- migrate:up
ALTER TABLE credentials DROP CONSTRAINT credentials_role_check;
ALTER TABLE credentials ADD CONSTRAINT credentials_role_check
    CHECK (role = ANY (ARRAY['user'::text, 'business'::text, 'admin'::text, 'employee'::text]));

ALTER TABLE credentials
    ADD COLUMN isletme_id      UUID NULL REFERENCES credentials(id) ON DELETE CASCADE,
    ADD COLUMN sifre_degismeli BOOLEAN NOT NULL DEFAULT false;

-- Çalışanın işletmesi zorunlu, başkasının işletmesi olamaz.
ALTER TABLE credentials ADD CONSTRAINT credentials_calisan_isletme_check
    CHECK ((role = 'employee') = (isletme_id IS NOT NULL));

CREATE INDEX idx_credentials_isletme ON credentials (isletme_id) WHERE isletme_id IS NOT NULL;

-- migrate:down
DROP INDEX IF EXISTS idx_credentials_isletme;
ALTER TABLE credentials DROP CONSTRAINT IF EXISTS credentials_calisan_isletme_check;
DELETE FROM credentials WHERE role = 'employee';
ALTER TABLE credentials
    DROP COLUMN IF EXISTS sifre_degismeli,
    DROP COLUMN IF EXISTS isletme_id;
ALTER TABLE credentials DROP CONSTRAINT credentials_role_check;
ALTER TABLE credentials ADD CONSTRAINT credentials_role_check
    CHECK (role = ANY (ARRAY['user'::text, 'business'::text, 'admin'::text]));
