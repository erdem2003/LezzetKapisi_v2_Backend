-- #51 — Isletme Cekilisi (hafiza/cekilis.md). Isletme kendi menusunden bir urunu
-- N kisiye "commit-reveal" cekilisiyle verir; kazananlar KANITLANABILIR bicimde
-- secilir (bkz. cekilis.md SS5). Hic para akmaz — bedava urun kuponu.
--
-- NEDEN business_db (yeni servis DEGIL): kupon kullanimi TEK transaction'da uc sey
-- yapar — QR imzasini dogrula, PostGIS ile mesafe olc, kuponu isaretle. Ucu de
-- businesses.location'a bakiyor; ayri servis olsaydi kullanicinin yuzune bakan bir
-- islemi senkron ic HTTP cagrisina cevirirdi (cekilis.md SS2.2a).
--
-- NEDEN PROMOSYON BAYRAGI (asagidaki ALTER'lar): bu bir degerlendirme platformu ve
-- isletmeye "bedava urun verme" araci veriyoruz — sistemlestirilmis bir manipulasyon
-- vektoru ("kazandin ama 5 yildiz verirsen..."). check_ins.promosyon ile isaretlenen
-- ziyaret penceresinde yazilan puan, recompute_stats tarafindan hem average_star hem
-- average_star_verified hesabindan DISLANIR; yorum GORUNUR kalir (cekilis.md SS4).

-- migrate:up

CREATE TABLE cekilisler (
    cekilis_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    menu_id         UUID NOT NULL,              -- menu_db'de, cross-DB FK YOK (ev kurali)
    odul_adi        TEXT NOT NULL,              -- SNAPSHOT: isletme urunu sonra yeniden adlandirabilir
    odul_adet       INT NOT NULL CHECK (odul_adet > 0),
    durum           TEXT NOT NULL DEFAULT 'katilima_acik'
                        CHECK (durum IN ('katilima_acik', 'cekildi', 'iptal')),
    -- Commit-reveal: taahhut = sha256(seed), katilim ACILMADAN ONCE yayinlanir.
    -- seed_aciklandi cekilisten SONRA dolar; dolana kadar NULL kalmasi "henuz cekilmedi"
    -- demektir (durum sutunuyla ayni bilgiyi tekrarlamiyor, tarih/ispat amacli ayri alan).
    taahhut         CHAR(64) NOT NULL,          -- sha256(seed) hex, HERKESE ACIK
    seed_aciklandi  CHAR(64),
    katilim_baslangic TIMESTAMPTZ NOT NULL DEFAULT now(),
    katilim_bitis   TIMESTAMPTZ NOT NULL,
    -- DONMUS degerler (check_ins.usable_from/expires_at deseninin aynisi): ayar
    -- degisince gecmis cekilislerin anlami geriye donuk degismesin.
    kupon_gecerlilik_gun INT NOT NULL CHECK (kupon_gecerlilik_gun > 0),
    katilim_yaricap_m INT NOT NULL CHECK (katilim_yaricap_m > 0),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (katilim_bitis > katilim_baslangic)
);
CREATE INDEX idx_cekilisler_business ON cekilisler (business_id, created_at DESC);
CREATE INDEX idx_cekilisler_feed ON cekilisler (durum, katilim_bitis);

-- AYRI TABLO (cekilisler'e sutun degil): SELECT * ile sizmasin, ayrica ayri
-- yetkilendirilebilsin. Tohum kazananlar belirlenene kadar KIMSEYE (isletmeye dahi)
-- gorunmemeli — cekilis.md SS5.2 "isletme tohumu goremez" garantisi buradan gelir.
CREATE TABLE cekilis_gizli (
    cekilis_id UUID PRIMARY KEY REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    seed BYTEA NOT NULL
);

-- PRIMARY KEY (cekilis_id, user_id) -> tek katilim garantisi SQL seviyesinde.
CREATE TABLE cekilis_katilimlar (
    cekilis_id UUID NOT NULL REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    user_id    UUID NOT NULL,
    mesafe_m   DOUBLE PRECISION NOT NULL CHECK (mesafe_m >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (cekilis_id, user_id)
);

CREATE TABLE cekilis_kuponlar (
    kupon_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cekilis_id  UUID NOT NULL REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    user_id     UUID NOT NULL,
    durum       TEXT NOT NULL DEFAULT 'olusturuldu'
                    CHECK (durum IN ('olusturuldu', 'kullanildi', 'suresi_doldu')),
    gecerli_bitis TIMESTAMPTZ NOT NULL,         -- DONMUS: kupon_gecerlilik_gun'dan hesaplanip satira yazilir
    kullanildi_at TIMESTAMPTZ,
    kullanim_mesafe_m DOUBLE PRECISION,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (cekilis_id, user_id)
);
CREATE INDEX idx_cekilis_kuponlar_user ON cekilis_kuponlar (user_id, durum);

-- ============ Manipulasyon korumasi (cekilis.md SS4) ============
-- Kupon kullanimiyla acilan check-in promosyon=true isaretlenir. O ziyaret
-- penceresinde yazilan puan/yorum promosyon_ziyareti=true alir.
ALTER TABLE check_ins         ADD COLUMN promosyon          BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_stars    ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_comments ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;

-- migrate:down
ALTER TABLE business_comments DROP COLUMN IF EXISTS promosyon_ziyareti;
ALTER TABLE business_stars    DROP COLUMN IF EXISTS promosyon_ziyareti;
ALTER TABLE check_ins         DROP COLUMN IF EXISTS promosyon;
DROP TABLE IF EXISTS cekilis_kuponlar;
DROP TABLE IF EXISTS cekilis_katilimlar;
DROP TABLE IF EXISTS cekilis_gizli;
DROP TABLE IF EXISTS cekilisler;
