-- #5 — Favori / kaydetme.
--
-- NEDEN user_db (business_db ya da menu_db değil):
--   Favori KULLANICININ verisidir, işletmenin değil. "Favorilerim" ekranı kullanıcı
--   kimliğiyle okunur; hedefin (işletme/menü) detayını mobil ilgili servisten çeker.
--   Cross-DB join yok.
--
--   ⚠️ Bu, #2'nin (yorum oyu → business_db/menu_db) TAM TERSİ gerekçedir ve ikisi
--   birlikte savunulur: **veri, birlikte okunduğu yerde durur.** Oy sayacı yorumla
--   birlikte okunuyordu; favori kullanıcıyla birlikte okunuyor.
--
-- target_type + target_id: polimorfik hedef. FK YOK — hedef BAŞKA veritabanlarında
-- (business_db.businesses / menu_db.menu_items). Silinen hedefin favorisi ölü kayıt
-- olarak kalır; mobil toplu okuma ucundan (batch) dönmeyen id'yi listeden eler.
-- Bu, dağıtık sistemde kabul edilen bir ödün: referans bütünlüğü DB'de değil,
-- okuma anında sağlanır.

-- migrate:up

CREATE TABLE favorites (
    user_id     UUID NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('business', 'menu')),
    target_id   UUID NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, target_type, target_id)   -- aynı kayıt iki kez eklenemez → idempotent
);

-- "Favorilerim" (en yeni önce) — PK'nin sol öneki user_id olsa da created_at DESC
-- sıralaması için ayrı index gerekir.
CREATE INDEX idx_favorites_user ON favorites (user_id, created_at DESC);

-- migrate:down

DROP TABLE IF EXISTS favorites;
