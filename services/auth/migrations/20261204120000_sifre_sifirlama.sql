-- Şifremi unuttum (2026-12-04) — e-postaya giden 6 haneli kodun izi.
--
-- Kodun KENDİSİ tutulmaz, SHA-256 hash'i tutulur (e-posta doğrulamadaki gibi).
-- Hesap başına tek satır: yeni kod istendiğinde üstüne yazılır, başarılı sıfırlamada silinir.
--   deneme   : yanlış kod sayısı (sınır aşılınca kod geçersiz, yenisi istenmeli)
--   gonderim : bu satır yaşadıkça kaç kod gönderildi (e-posta bombası sınırı)

-- migrate:up
CREATE TABLE sifre_sifirlama (
    credential_id UUID PRIMARY KEY REFERENCES credentials(id) ON DELETE CASCADE,
    kod_hash      TEXT NOT NULL,
    bitis         TIMESTAMPTZ NOT NULL,
    deneme        INT NOT NULL DEFAULT 0,
    gonderim      INT NOT NULL DEFAULT 1,
    olusturma     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE IF EXISTS sifre_sifirlama;
