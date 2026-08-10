-- Auth servisi — ilk şema (credentials + refresh_tokens)
-- Uygulama: dbmate (up/down bloklarıyla). ORM yok; ham SQL.
-- Not: e-posta doğrulama KODU burada TUTULMAZ; Redis'te TTL ile (verify:{email}, 10 dk).

-- migrate:up

-- gen_random_uuid() için (Postgres 13+ ile gelir; eski sürümde pgcrypto sağlar)
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- credentials: kimlik doğrulama (kim, hangi rol, şifre hash'i, e-posta doğrulandı mı)
CREATE TABLE credentials (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email          TEXT UNIQUE NOT NULL,
    password_hash  TEXT NOT NULL,                                  -- bcrypt
    role           TEXT NOT NULL CHECK (role IN ('user','business')),
    email_verified BOOLEAN NOT NULL DEFAULT false,                 -- SMTP doğrulaması sonrası true
    verified_at    TIMESTAMPTZ,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- email zaten UNIQUE olduğu için ayrıca index'e gerek yok (UNIQUE index'i kendi oluşturur).

-- refresh_tokens: uzun ömürlü refresh token'ların kaydı (iptal/rotasyon için)
CREATE TABLE refresh_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id  UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,  -- token kimin?
    token_hash  TEXT NOT NULL,                                     -- token'ın kendisi değil, hash'i
    expires_at  TIMESTAMPTZ NOT NULL,
    revoked     BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Bir kullanıcının token'larını bulmak için (logout / hepsini iptal et)
CREATE INDEX idx_refresh_tokens_subject ON refresh_tokens (subject_id);
-- Gelen token'ı hash'iyle doğrularken hızlı arama
CREATE INDEX idx_refresh_tokens_hash ON refresh_tokens (token_hash);

-- migrate:down

DROP TABLE IF EXISTS refresh_tokens;
DROP TABLE IF EXISTS credentials;
