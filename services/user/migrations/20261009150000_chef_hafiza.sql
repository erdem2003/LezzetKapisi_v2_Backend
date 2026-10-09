-- Chef v2 kalıcı hafıza (hafiza/chef-v2.md §15 "Kalıcı hafıza (v2) ve KVKK", §23).
--
-- NEDEN user_db (kullanıcı kararı, 2026-10-09): Defter ve sohbet geçmişi KULLANICIYLA birlikte
-- okunur ("Tadım benim hakkımda ne biliyor", "eski sohbetlerim"). Chef hiçbir DB'ye bağlanmaz;
-- user servisinin iç uçlarını çağırır. Hesap silme (KVKK) zaten user servisinden geçtiği için
-- yeni bir silme ayağı gerekmez. Reddedilen: chatbot'a kendi DB'si (yeni DB + yeni silme ayağı).
--
-- AÇIK RIZA: chef_hafiza.acik=false iken HİÇBİR ŞEY yazılmaz (oturum hafızası Redis'te 24 saat,
-- sonra unutulur — Figma 40). Rıza ilk tanışmada sorulur; Defter'den her an kapatılır.
--
-- HASSASİYET (alerji vb.) özel nitelikli veri sayılabilir: YALNIZ kullanıcı elle girer,
-- Tadım sohbetten ÇIKARMAZ (CHECK ile zorlanıyor, uygulama atlansa bile).

-- migrate:up
CREATE TABLE chef_hafiza (
    user_id     UUID        PRIMARY KEY,
    acik        BOOLEAN     NOT NULL DEFAULT false,
    riza_at     TIMESTAMPTZ,                          -- son "evet" anı (kanıt)
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE chef_defter (
    bilgi_id    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID        NOT NULL,
    tur         TEXT        NOT NULL CHECK (tur IN ('tercih', 'hassasiyet', 'not')),
    metin       TEXT        NOT NULL CHECK (char_length(metin) BETWEEN 1 AND 200),
    kaynak      TEXT        NOT NULL CHECK (kaynak IN ('tadim', 'kullanici')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (tur <> 'hassasiyet' OR kaynak = 'kullanici')
);
-- Aynı bilgi iki kez yazılmasın (Tadım her turda "acı sevmez" çıkarabilir) → idempotent ekleme.
CREATE UNIQUE INDEX uq_chef_defter_metin ON chef_defter (user_id, lower(metin));

CREATE TABLE chef_sohbet (
    sohbet_id     TEXT        PRIMARY KEY CHECK (sohbet_id ~ '^[0-9a-f]{32}$'),  -- chatbot üretir
    user_id       UUID        NOT NULL,
    baslik        TEXT        NOT NULL,               -- ilk soru (kısaltılmış)
    ozet          TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    son_mesaj_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Sohbet geçmişi ekranı: kullanıcının sohbetleri, en yeni önce.
CREATE INDEX idx_chef_sohbet_kullanici ON chef_sohbet (user_id, son_mesaj_at DESC);

CREATE TABLE chef_mesaj (
    mesaj_id    BIGSERIAL   PRIMARY KEY,
    sohbet_id   TEXT        NOT NULL REFERENCES chef_sohbet(sohbet_id) ON DELETE CASCADE,
    rol         TEXT        NOT NULL CHECK (rol IN ('kullanici', 'asistan')),
    metin       TEXT        NOT NULL,
    kartlar     TEXT,                                 -- ekrandaki kartların kısa özeti (oturum.kart_ozeti)
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Eski sohbete dönüş: bir sohbetin mesajları sırayla.
CREATE INDEX idx_chef_mesaj_sohbet ON chef_mesaj (sohbet_id, mesaj_id);

-- migrate:down
DROP TABLE IF EXISTS chef_mesaj;
DROP TABLE IF EXISTS chef_sohbet;
DROP TABLE IF EXISTS chef_defter;
DROP TABLE IF EXISTS chef_hafiza;
