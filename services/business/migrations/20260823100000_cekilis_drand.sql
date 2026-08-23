-- #51 SS5.3 -- drand (League of Entropy) katmani: commit-reveal'in (cekilis.md SS5.1)
-- kapatmadigi son bosluk. Yayinlanan katilimci listesi verildiginde secim fonksiyonunun
-- egilmedigini kanitliyoruz ama platformun KENDISI tohumu bastan bildigi icin, katilimlar
-- geldikce skorlari hesaplayip kendi hesabini ogutmesine karsi bu sema TEK BASINA korumasiz.
-- Kapatan katman: final_seed = HMAC(seed, drand_round_degeri) -- taahhut aninda HENUZ VAR
-- OLMAYAN bir kamusal rastgelelik karistirilir.
--
-- IKI AYRI ALAN olmasinin nedeni: drand_round "taahhut edildi mi" (olusturma aninda,
-- best-effort -- drand erisilemezse NULL kalir, cekilis yine de acilir), drand_kullanildi
-- "cekilis ANINDA gercekten kullanildi mi" (round taahhut edilmis olsa bile draw aninda
-- drand'a erisilemezse tohum-tek moduna SESSIZCE degil GORUNUR bicimde dusulur -- bu kayda
-- gecer, gizlenmez). shared/drand.py.

-- migrate:up
ALTER TABLE cekilisler ADD COLUMN drand_round BIGINT;
ALTER TABLE cekilisler ADD COLUMN drand_kullanildi BOOLEAN NOT NULL DEFAULT false;

-- migrate:down
ALTER TABLE cekilisler DROP COLUMN IF EXISTS drand_kullanildi;
ALTER TABLE cekilisler DROP COLUMN IF EXISTS drand_round;
