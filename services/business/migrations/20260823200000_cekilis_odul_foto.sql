-- #51 -- Odulun FOTOGRAFI. Cekilis kartlari "5 x Erdo Bulgur" yaziyordu ama gorsel
-- gostermiyordu; bir yemek cekilisinde odulun neye benzedigi katilim kararinin parcasi.
--
-- NEDEN SNAPSHOT (JOIN DEGIL): fotograf menu_items.food_photo_url'de, yani menu_db'de.
-- business_db'den oraya cross-DB JOIN atilamaz (ev kurali) -- ama asil sebep bu degil:
-- odul_adi da ayni sebeple snapshot'lanmisti. Isletme urunu sonradan degistirebilir,
-- fotografini guncelleyebilir ya da urunu tamamen silebilir. Gecmis bir cekilisin odulu,
-- CEKILIS ACILDIGI ANDA neydiyse o kalmali -- aksi halde kullanici "ben buna katilmamistim"
-- der ve hakli olur. check_ins.usable_from/expires_at ve odul_adi ile ayni desen.
--
-- NULL'lanabilir: fotografi olmayan menu ogesi var (food_photo_url zorunlu degil) ve
-- eski cekilislerde bu alan hic doldurulmadi. Arayuz null gelince yer tutucu cizer.

-- migrate:up
ALTER TABLE cekilisler ADD COLUMN odul_foto TEXT;

-- migrate:down
ALTER TABLE cekilisler DROP COLUMN IF EXISTS odul_foto;
