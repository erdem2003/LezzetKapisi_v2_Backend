-- migrate:up
-- Faz 11 — masa rezervasyonu (hafiza/faz11.md).
--
-- Kapsam (RAKIP_ANALIZI §5, 2026-09-26 kullanıcı kararıyla daraltıldı): kullanıcı, işletme
-- izin verirse uygun saatte bir MASAYA rezervasyon yapar. Ödeme/kapora YOK.
--
-- Çift rezervasyonu uygulama değil VERİTABANI engeller: aynı masada çakışan iki aktif
-- aralık EXCLUDE kısıtıyla yazılamaz. Aynı anda gelen iki istekten ikincisi
-- exclusion_violation alır (router 409'a çevirir). Uygulama kontrolü yalnız kullanıcıya
-- güzel mesaj ve öneri üretmek için; doğruluk kısıtın işi.

CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Çalışan yetkilerine 'rezervasyon' (onayla/reddet/geldi/gelmedi, ayar değil — ayar sahibin).
ALTER TABLE calisanlar DROP CONSTRAINT IF EXISTS calisanlar_yetkiler_check;
ALTER TABLE calisanlar ADD CONSTRAINT calisanlar_yetkiler_check
    CHECK (yetkiler <@ ARRAY['kayit', 'masa_durum', 'masa_duzen', 'rapor', 'rezervasyon']::text[]);

CREATE TABLE rezervasyon_ayar (
    business_id     UUID PRIMARY KEY REFERENCES businesses(business_id) ON DELETE CASCADE,
    aktif           BOOLEAN  NOT NULL DEFAULT false,
    otomatik_onay   BOOLEAN  NOT NULL DEFAULT false,
    slot_dk         SMALLINT NOT NULL DEFAULT 30  CHECK (slot_dk IN (15, 30, 60)),
    sure_dk         SMALLINT NOT NULL DEFAULT 90  CHECK (sure_dk BETWEEN 30 AND 240),
    min_onceden_dk  INT      NOT NULL DEFAULT 60  CHECK (min_onceden_dk BETWEEN 0 AND 10080),
    max_gun         SMALLINT NOT NULL DEFAULT 30  CHECK (max_gun BETWEEN 1 AND 90),
    iptal_son_dk    INT      NOT NULL DEFAULT 120 CHECK (iptal_son_dk BETWEEN 0 AND 2880),
    max_kisi        SMALLINT NOT NULL DEFAULT 8   CHECK (max_kisi BETWEEN 1 AND 20),
    guncellendi_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE rezervasyonlar (
    rez_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id     UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    -- Masa silinirse geçmiş kayıt kalır (rapor/gelmeme sayımı), masa bağı düşer.
    -- Gelecekteki aktif rezervasyonu olan masa zaten silinemez (repo 409).
    masa_id         UUID NULL REFERENCES salon_masalar(masa_id) ON DELETE SET NULL,
    user_id         UUID NOT NULL,            -- auth kimliği (cross-db FK yok)
    ad              TEXT NOT NULL CHECK (length(ad) BETWEEN 1 AND 40),   -- anlık görüntü
    kisi            SMALLINT NOT NULL CHECK (kisi BETWEEN 1 AND 20),
    zaman           TSTZRANGE NOT NULL CHECK (NOT isempty(zaman)),
    durum           TEXT NOT NULL DEFAULT 'bekliyor'
                    CHECK (durum IN ('bekliyor', 'onayli', 'reddedildi', 'iptal',
                                     'suresi_doldu', 'geldi', 'gelmedi')),
    notu            TEXT NULL CHECK (length(notu) <= 200),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    karar_veren_id  UUID NULL,
    karar_at        TIMESTAMPTZ NULL,
    CONSTRAINT rezervasyon_cakisma EXCLUDE USING gist (masa_id WITH =, zaman WITH &&)
        WHERE (durum IN ('bekliyor', 'onayli', 'geldi'))
);

CREATE INDEX rezervasyonlar_isletme_zaman ON rezervasyonlar (business_id, lower(zaman));
CREATE INDEX rezervasyonlar_kullanici_zaman ON rezervasyonlar (user_id, lower(zaman));

-- migrate:down
DROP TABLE IF EXISTS rezervasyonlar;
DROP TABLE IF EXISTS rezervasyon_ayar;
ALTER TABLE calisanlar DROP CONSTRAINT IF EXISTS calisanlar_yetkiler_check;
ALTER TABLE calisanlar ADD CONSTRAINT calisanlar_yetkiler_check
    CHECK (yetkiler <@ ARRAY['kayit', 'masa_durum', 'masa_duzen', 'rapor']::text[]);
