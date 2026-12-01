-- Test raporu 2026-11-24 #20 — kaybolan yanıtın tekrarı hırsızlık sayılmasın.
--
-- Olay (cihaz testi 2026-11-25): /auth/refresh sunucuda başarılı oldu (R1 yakıldı, R2 basıldı)
-- ama yanıt ağ kopmasında telefona ulaşmadı. OkHttp isteği AYNI R1 ile tekrarladı; sunucu
-- "yakılmış token yeniden geldi = çalıntı" deyip kullanıcının TÜM oturumlarını kapattı.
--
-- Çözüm: rotasyonun izini tut. Yakılmış token KISA bir pencere içinde tekrar gelirse VE
-- yerine basılan token HİÇ KULLANILMAMIŞSA, bu bir tekrar denemesidir: sunucu AYNI ardılı
-- (deterministik olarak yeniden üretip) döndürür — yeni bir zincir açmaz. Ardıl kullanılmışsa
-- ya da pencere geçtiyse eski davranış (tüm oturumlar kapanır) aynen sürer.
--
--   rotated_at  : bu token'ın rotasyonla yakıldığı an
--   replaced_by : yerine basılan token (ardıl). Ardıl silinirse (logout) bağ NULL olur.

-- migrate:up
ALTER TABLE refresh_tokens
    ADD COLUMN rotated_at  TIMESTAMPTZ,
    ADD COLUMN replaced_by UUID REFERENCES refresh_tokens(id) ON DELETE SET NULL;

-- migrate:down
ALTER TABLE refresh_tokens
    DROP COLUMN IF EXISTS replaced_by,
    DROP COLUMN IF EXISTS rotated_at;
