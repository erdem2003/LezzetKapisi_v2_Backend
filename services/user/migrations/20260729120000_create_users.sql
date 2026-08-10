-- User servisi — users: kullanıcı PROFİLİ (kimlik DEĞİL). Auth = kimlik (credentials),
-- User = profil. user_id ÜRETİLMEZ: credentials.id (= JWT sub) ile birebir aynıdır
-- (cross-db FK YOK; ilişki JWT + uygulama düzeyinde kurulur). Şifre/e-posta BURADA YOK —
-- e-postanın tek kaynağı auth_db.credentials (business kararıyla aynı).
--
-- Alanlar eski projeyle (LezzetKapisi/Model/User.kt) uyumlu; iki BİLİNÇLİ sapma:
--   • email çıkarıldı  → tek kaynak Auth.
--   • city  çıkarıldı  → user hareketli; "yakınımdaki" cihaz GPS'inden gelir (kayıtlı şehir gerekmez).

-- migrate:up

CREATE TABLE users (
    user_id        UUID PRIMARY KEY,                       -- = credentials.id (Auth) = JWT sub; ÜRETİLMEZ
    username       TEXT NOT NULL,                          -- görünen ad
    username_lower TEXT NOT NULL,                          -- benzersizlik + arama (büyük/küçük harf duyarsız)
    gender         TEXT,                                   -- opsiyonel (serbest metin)
    profile_photo  TEXT,                                   -- Media (GCS) URL'i (binary değil)
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()      -- profil düzenlenince güncellenir
);

-- Kullanıcı adı benzersiz + aranabilir (case-insensitive) → businesses.business_name_lower deseni.
CREATE UNIQUE INDEX idx_users_username_lower ON users (username_lower);

-- migrate:down

DROP TABLE IF EXISTS users;
