-- Kullanıcı profiline şehir (il) — plaka kodu ("06"), businesses.city ile aynı biçim.
--
-- KARAR DEĞİŞİKLİĞİ (2026-09-28, kullanıcı kararı): create_users.sql'de city bilinçli
-- çıkarılmıştı ("user hareketli; yakınımdaki GPS'ten gelir"). O gerekçe hâlâ geçerli:
-- "yakınımdaki" yine GPS'ten gelir, bu sütun onun yerine geçmez. Bu, kullanıcının
-- profil tamamlamada seçtiği "memleket/yaşadığı il" bilgisidir — profilde gösterilir.
--
-- NULL olabilir: eski profillerde yok, alan opsiyonel.
-- FK YOK: il listesi (cities) business_db'de; database-per-service. Biçim pydantic'te
-- (iki hane) doğrulanır, var olan bir plaka olduğu istemcinin /geo/cities listesinden gelir.

-- migrate:up

ALTER TABLE users ADD COLUMN city TEXT;

-- migrate:down

ALTER TABLE users DROP COLUMN IF EXISTS city;
