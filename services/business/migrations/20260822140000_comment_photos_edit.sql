-- #7 (yorumda fotograf) + #22 (yorum duzenleme ve degisiklik izi).
--
-- IKISI TEK MIGRATION'DA: ayni tabloya iki sutun ekliyorlar ve ayni uctan (yorum
-- guncelleme) kullanilacaklar. Ayirmak iki ALTER, iki dosya ve iki calisma demekti.

-- migrate:up

-- #7 — Yorumun fotograflari. Media Service + GCS ZATEN calisiyor: mobil once
-- Media'ya yukler, donen URL'leri burada saklariz.
--
-- NEDEN AYRI TABLO DEGIL (comment_photos): fotograflar yorumla BIRLIKTE okunuyor ve
-- BIRLIKTE siliniyor; ayri tablo her yorum listesine bir JOIN daha eklerdi. Sayi
-- kucuk (en fazla 3) ve sorgulanmiyorlar (kimse "fotografli yorumlari" filtrelemiyor)
-- → dizi dogru yapi. Filtreleme gerekirse cardinality(photo_urls) > 0 indekslenebilir.
ALTER TABLE business_comments
    ADD COLUMN photo_urls TEXT[] NOT NULL DEFAULT '{}',
    -- #22 — Duzenleme izi. NULL = hic duzenlenmemis.
    -- NEDEN GORUNUR TUTULUYOR: "duzenlendi" etiketi olmadan, bir isletme kotu bir
    -- yorumu cevapladiktan sonra yorumun degistirilmesi fark edilmezdi. Seffaflik
    -- yorumu yazana degil OKUYANA borclu oldugumuz sey.
    ADD COLUMN edited_at TIMESTAMPTZ;

-- En fazla 3 fotograf: bildirimde/kartta gorunen sayi zaten 3; sinirsiz birakmak
-- GCS maliyetini ve kart tasarimini istemciye birakmak olurdu.
ALTER TABLE business_comments
    ADD CONSTRAINT chk_business_comment_photos CHECK (cardinality(photo_urls) <= 3);

-- migrate:down
ALTER TABLE business_comments DROP CONSTRAINT IF EXISTS chk_business_comment_photos;
ALTER TABLE business_comments
    DROP COLUMN IF EXISTS edited_at,
    DROP COLUMN IF EXISTS photo_urls;
