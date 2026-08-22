-- #25 — OCR eslestirme icin TURKCE DUYARLI normalizasyon.
--
-- SORUN 1 — lower() locale'e bagli: PostgreSQL varsayilan (C/en_US) locale'de
--     lower('MERCIMEK') -> 'mercimek'    (I -> i)
-- ama Turkce'de buyuk I'nin kucugu 'ı'dir. Yani ayni kelime iki farkli sonuc verir.
--
-- SORUN 2 — ASIL SORUN: OCR ile menude yazilan metin GERCEKTEN farkli harfler
-- kullanabilir. "MERCIMEK" (noktasiz I) ile "Mercimek" (noktali i) FARKLI
-- karakterlerdir; hicbir dogru lower() bunlari esitleyemez.
--
--     OCR okur : MERCIMEK ÇORBASI   -> i harfleri NOKTASIZ buyuk I
--     Menude   : Mercimek Çorbası   -> i harfleri NOKTALI kucuk i
--
-- Bu #25 yazilirken ortaya cikti ve test yakaladi.
--
-- COZUM: eslestirme icin i/ı AYRIMINI TAMAMEN KALDIR (ikisini de 'i' yap).
-- Ayni sey diger Turkce harfler icin de: eslestirmede ç=c, ğ=g, ö=o, ş=s, ü=u.
--
-- ⚠️ BU BIR ARAMA NORMALIZASYONU, GORUNTULEME DEGIL. Yemek adi kullaniciya HER
-- ZAMAN orijinal haliyle gosteriliyor; bu fonksiyon yalnizca "ayni yemek mi"
-- sorusunu cevaplamak icin kullaniliyor. Aksi halde "Çorba" -> "corba" diye
-- gosterilirdi ki kabul edilemez.
--
-- YAN ETKI (kabul edilen): "sarı" ile "sari" ayni sayilir. Yemek adlarinda bu
-- ayrimin anlam degistirdigi bir ornek yok; OCR gurultusunu tolere etmek daha degerli.
--
-- IMMUTABLE: ifade indeksi gerekirse indekslenebilsin.

-- migrate:up
CREATE OR REPLACE FUNCTION _tr_lower(metin TEXT) RETURNS TEXT AS $$
    SELECT lower(translate($1,
        'IİıiÇçĞğÖöŞşÜü',
        'iiiiCcGgOoSsUu'));
$$ LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE;

-- migrate:down
DROP FUNCTION IF EXISTS _tr_lower(TEXT);
