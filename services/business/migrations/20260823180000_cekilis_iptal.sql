-- #51 -- Cekilisin ISLETME TARAFINDAN iptali ve ERKEN cekilmesi.
--
-- Yeni tablo YOK, yeni durum degeri de YOK: durum sutunu zaten
-- CHECK (durum IN ('katilima_acik','cekildi','iptal')) ile 'iptal'i tasiyordu ve
-- cekilis_repo.mark_cancelled onu yaziyordu -- ama yalnizca SISTEM yolundan
-- (ZADD patladi / katilimci yok). Isletmenin kendi iradesiyle iptali icin eksik
-- olan sey durum degeri degil, KAYIT: neden iptal edildi ve ne zaman.
--
-- iptal_sebebi / iptal_edildi_at NEDEN GEREKLI: bugun uc ayri olay ayni 'iptal'
-- degerini paylasiyor (zamanlayici yazilamadi, kimse katilmadi, isletme vazgecti).
-- Katilana "cekilis iptal edildi" bildirimi gonderiyorsak, sebebi de saklamak
-- zorundayiz -- aksi halde kullanici sorunca cevap veremeyiz. NULL kalabilir:
-- sistem yolundan iptal edilenlerde sebep yoktur, bu bilincli bir ayrimdir.
--
-- erken_cekildi NEDEN AYRI BIR SUTUN: bugun drand_kullanildi=false HEM "drand
-- erisilemedi" HEM "round henuz uretilmemisti" demek -- ayirt edilemiyor. Erken
-- cekiliste drand round'u GELECEKTEKI bir round'a yeniden taahhut ediliyor
-- (routers/cekilis.py, cekilis.md SS5.3), yani kanit katmani KORUNUYOR; ama
-- cekilisin planlanandan once cekildigi bilgisi dogrulama ucunda gorunur olmali.
-- Bunu drand_kullanildi'ya yuklemek iki farkli olguyu tek bayrakta ezerdi.

-- migrate:up
ALTER TABLE cekilisler ADD COLUMN iptal_sebebi TEXT;
ALTER TABLE cekilisler ADD COLUMN iptal_edildi_at TIMESTAMPTZ;
ALTER TABLE cekilisler ADD COLUMN erken_cekildi BOOLEAN NOT NULL DEFAULT false;

-- migrate:down
ALTER TABLE cekilisler DROP COLUMN IF EXISTS erken_cekildi;
ALTER TABLE cekilisler DROP COLUMN IF EXISTS iptal_edildi_at;
ALTER TABLE cekilisler DROP COLUMN IF EXISTS iptal_sebebi;
