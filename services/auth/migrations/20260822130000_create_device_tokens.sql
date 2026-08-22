-- #13 — Push bildirimi icin cihaz jetonlari.
--
-- NEDEN auth_db: cihaz jetonu bir KULLANICIYA degil bir HESABA aittir ve `credentials`
-- her iki rolu de (user + business) tutan tek tablodur. user_db'de olsaydi isletme
-- hesaplarina push gonderilemezdi; business_db'de olsaydi kullanicilara.
--
-- Desen `refresh_tokens` ile birebir ayni: hesaba bagli, cihaz basina bir satir,
-- hesap silinince CASCADE ile gider. Yeni bir kavram ogrenmiyoruz.

-- migrate:up
CREATE TABLE device_tokens (
    token       TEXT PRIMARY KEY,                                   -- FCM registration token
    subject_id  UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
    platform    TEXT NOT NULL DEFAULT 'android' CHECK (platform IN ('android', 'ios', 'web')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Her acilista tazelenir; olu cihazlari (uygulama silinmis) ayirt etmek icin.
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- NEDEN token BIRINCIL ANAHTAR: ayni jeton baska bir hesaba gecebilir (telefonu
-- devreden kullanici, ayni cihazda ikinci hesapla giris). O zaman satir SAHIP
-- DEGISTIRIR, yenisi acilmaz — yoksa eski sahibin bildirimi yeni sahibin telefonuna
-- duserdi. Upsert (ON CONFLICT token) bunu tek satirda cozuyor.

-- SICAK SORGU: "bu hesabin cihazlari" (Push Worker her bildirimde sorar)
CREATE INDEX idx_device_tokens_subject ON device_tokens (subject_id);

-- migrate:down
DROP TABLE IF EXISTS device_tokens;
