-- Faz 10 — anlık doluluk, çalışanlar, salon (masa/koltuk), sakinleşince haber ver,
-- gerçek popüler saatler.
--
-- Kapsam sınırı (RAKIP_ANALIZI §5): ödeme yok, sipariş içeriği yok, rezervasyon sistemi
-- yok. "sipariş" yalnız sayaç; masa "rezerve" durumu çalışanın elle koyduğu etikettir.
--
-- Hepsi businesses'a ON DELETE CASCADE bağlı: işletme silinince (KVKK iç silme ucu)
-- kendiliğinden temizlenir. Çalışan KİMLİĞİ auth_db'de; burada yalnız işletmeye bağı ve
-- yetkileri (cross-db FK yok, calisan_id = credentials.id).

-- migrate:up
CREATE TABLE calisanlar (
    calisan_id  UUID PRIMARY KEY,                       -- = auth credentials.id (role employee)
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    ad          TEXT NOT NULL CHECK (length(ad) BETWEEN 1 AND 60),
    email       TEXT NOT NULL,                          -- liste için anlık görüntü (değişmez)
    yetkiler    TEXT[] NOT NULL DEFAULT '{}'
                CHECK (yetkiler <@ ARRAY['kayit', 'masa_durum', 'masa_duzen', 'rapor']::text[]),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_calisanlar_business ON calisanlar (business_id);

-- Anlık sayaçlar: business_stats deseni (profil cache'ine girmez). `gun` İstanbul tarihi;
-- farklıysa ilk yazma/okuma sayaçları sıfırlar (cronjob yok).
CREATE TABLE doluluk_anlik (
    business_id    UUID PRIMARY KEY REFERENCES businesses(business_id) ON DELETE CASCADE,
    iceride        INT NOT NULL DEFAULT 0 CHECK (iceride >= 0),
    kuyruk         INT NOT NULL DEFAULT 0 CHECK (kuyruk >= 0),
    kapasite_elle  INT NULL CHECK (kapasite_elle BETWEEN 1 AND 5000),   -- masa düzeni yoksa
    gun            DATE NOT NULL DEFAULT (now() AT TIME ZONE 'Europe/Istanbul')::date,
    guncellendi_at TIMESTAMPTZ NULL
);

-- Salon alanları: bir işletmenin katları (Zemin, 1. kat, Çatı) YA DA bölümleri (Bölüm 1,
-- Bölüm 2, Teras). İkisi aynı yapı; `tur` yalnız etiket ve sıralama içindir. Her alanın
-- ortamı (iç/teras/bahçe/çatı/dış) ve manzarası var — kullanıcı "deniz manzaralı boş masa"
-- arayabilsin, mobil sahneyi manzaraya göre çizsin (dalga şeridi, ağaçlar, dağ silueti).
CREATE TABLE salon_alanlari (
    alan_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    ad          TEXT NOT NULL CHECK (length(ad) BETWEEN 1 AND 30),
    tur         TEXT NOT NULL DEFAULT 'kat' CHECK (tur IN ('kat', 'bolum')),
    sira        SMALLINT NOT NULL DEFAULT 0,
    ortam       TEXT NOT NULL DEFAULT 'ic' CHECK (ortam IN ('ic', 'teras', 'bahce', 'cati', 'dis')),
    manzara     TEXT NOT NULL DEFAULT 'yok'
                CHECK (manzara IN ('yok', 'deniz', 'orman', 'dag', 'gol', 'sehir', 'bahce')),
    UNIQUE (business_id, ad)
);
CREATE INDEX idx_salon_alanlari_business ON salon_alanlari (business_id, sira);
-- Keşif filtresi ("deniz manzaralı") alan manzarasından.
CREATE INDEX idx_salon_alanlari_manzara ON salon_alanlari (manzara) WHERE manzara <> 'yok';

-- Masalar: alan içinde ızgara koordinatı (x, y), izometrik çizim mobilde. Aynı alanda aynı
-- hücreye iki masa konmaz. Masası olan alan silinemez (NO ACTION; RESTRICT değil: işletme
-- silinirken alan ve masa aynı ifadede CASCADE ile gider, kontrol ifade sonunda yapılmalı).
-- manzarali: cam kenarı / manzaraya bakan masa ("deniz manzaralı 2 boş masa").
CREATE TABLE salon_masalar (
    masa_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id      UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    alan_id          UUID NOT NULL REFERENCES salon_alanlari(alan_id),   -- NO ACTION: bkz. yukarı
    ad               TEXT NOT NULL CHECK (length(ad) BETWEEN 1 AND 20),
    koltuk           SMALLINT NOT NULL CHECK (koltuk BETWEEN 1 AND 20),
    x                SMALLINT NOT NULL CHECK (x BETWEEN 0 AND 29),
    y                SMALLINT NOT NULL CHECK (y BETWEEN 0 AND 29),
    sekil            TEXT NOT NULL DEFAULT 'kare'
                     CHECK (sekil IN ('kare', 'yuvarlak', 'uzun', 'bar', 'loca')),
    manzarali        BOOLEAN NOT NULL DEFAULT false,
    durum            TEXT NOT NULL DEFAULT 'bos'
                     CHECK (durum IN ('bos', 'dolu', 'rezerve', 'temizleniyor')),
    dolu_koltuk      SMALLINT NOT NULL DEFAULT 0,
    durum_degisti_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (dolu_koltuk BETWEEN 0 AND koltuk),
    CHECK ((durum = 'dolu') = (dolu_koltuk > 0)),
    UNIQUE (alan_id, x, y)
);
CREATE INDEX idx_salon_masalar_business ON salon_masalar (business_id);
CREATE INDEX idx_salon_masalar_alan ON salon_masalar (alan_id);

-- Olay günlüğü: rapor, masa kalma süresi (akıllı bekleme). 90 günden eskisi yazma yolunda
-- tembel silinir. yapan_id = işletme sahibi ya da çalışan (credentials.id).
CREATE TABLE doluluk_olaylari (
    olay_id     BIGSERIAL PRIMARY KEY,
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    yapan_id    UUID NOT NULL,
    tur         TEXT NOT NULL CHECK (tur IN ('giris', 'cikis', 'siparis', 'kuyruk_ekle',
                                             'kuyruk_cikar', 'masa_dolu', 'masa_bos',
                                             'masa_rezerve', 'masa_temizleniyor')),
    adet        INT NOT NULL DEFAULT 1 CHECK (adet BETWEEN 0 AND 100),
    masa_id     UUID NULL,
    sure_dk     INT NULL,                               -- masa_bos: kaç dk dolu kaldı
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_doluluk_olaylari ON doluluk_olaylari (business_id, created_at DESC);

-- Sakinleşince haber ver: oranı düşüren yazmada kontrol edilir, push sonrası silinir;
-- 3 saatten eskisi geçersiz (okuma/yazmada tembel silinir).
CREATE TABLE doluluk_abonelik (
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    user_id     UUID NOT NULL,
    esik        REAL NOT NULL DEFAULT 0.7 CHECK (esik > 0 AND esik <= 1),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, user_id)
);

-- Gerçek popüler saatler: her yazmada o saatin ortalamasına bir örnek eklenir.
CREATE TABLE doluluk_saatlik (
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    dow         SMALLINT NOT NULL CHECK (dow BETWEEN 1 AND 7),     -- ISO: 1 = Pazartesi
    hour        SMALLINT NOT NULL CHECK (hour BETWEEN 0 AND 23),
    toplam_oran DOUBLE PRECISION NOT NULL DEFAULT 0,
    ornek       INT NOT NULL DEFAULT 0,
    gun_sayisi  INT NOT NULL DEFAULT 0,                             -- örnek düşen farklı gün
    son_gun     DATE NULL,
    PRIMARY KEY (business_id, dow, hour)
);

-- migrate:down
DROP TABLE IF EXISTS doluluk_saatlik;
DROP TABLE IF EXISTS doluluk_abonelik;
DROP TABLE IF EXISTS doluluk_olaylari;
DROP TABLE IF EXISTS salon_masalar;
DROP TABLE IF EXISTS salon_alanlari;
DROP TABLE IF EXISTS doluluk_anlik;
DROP TABLE IF EXISTS calisanlar;
