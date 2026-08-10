-- Auth servisi — e-posta doğrulama kodları (Redis yerine Postgres tabloda).
-- Karar notu: veri_modeli.md kodu Redis'te tutuyordu; bu projede tabloya alındı
-- (3 deneme sayacı + yeniden üretim sayacı tek satırda, transactional tutulsun diye).

-- migrate:up

CREATE TABLE email_verifications (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    credential_id UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
    code_hash     TEXT NOT NULL,             -- 6 haneli kodun hash'i (düz metin değil)
    attempts      INT  NOT NULL DEFAULT 0,   -- kaç kez YANLIŞ girildi; 3'te sıfırlanıp yeni kod
    resend_count  INT  NOT NULL DEFAULT 0,   -- kaç kez yeni kod üretildi (e-posta bombasını sınırlar)
    expires_at    TIMESTAMPTZ NOT NULL,      -- ör. now() + 10 dk
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (credential_id)                    -- kişi başına tek aktif kod
);

-- Doğrulama akışında satıra hep credential_id ile erişilir; UNIQUE zaten index sağlar.

-- migrate:down

DROP TABLE IF EXISTS email_verifications;
