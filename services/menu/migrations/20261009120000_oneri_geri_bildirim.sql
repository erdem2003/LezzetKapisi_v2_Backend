-- Chef v2 öneri motoru (hafiza/chef-v2.md §15, §18): "Senin için" önerilerine kullanıcı
-- geri bildirimi. Neden menu_db: geri bildirim, öneri sorgusuyla (recommend_for_user)
-- BİRLİKTE okunur; başka DB'de dursaydı her öneri isteği cross-DB birleştirme isterdi.
--
-- Kullanıcı × yemek başına TEK satır (son karar geçerli): aynı yemeğe önce "bana göre değil"
-- sonra "daha çok böyle" denirse ikincisi geçerlidir. Upsert ile idempotent.
--
-- tur:   'begen'   → "Daha çok böyle": yemeğin kategorilerine 30 gün ek ağırlık
--        'begenme' → "Bana göre değil": yemek 30 gün önerilmez; neden ek kural taşır:
--   neden 'uzak'   → aynı işletmeden öneriler 30 gün cezalı (konum business servisinde;
--                    mesafe JOIN'i yapılmaz, işletme bazlı ceza)
--         'pahali' → bu yemeğin fiyatı ve üstü 30 gün cezalı
--         'mutfak' → yemeğin kategorileri 30 gün cezalı
--         'gittim' → yemek KALICI olarak önerilmez (denenmiş sayılır)

-- migrate:up
CREATE TABLE oneri_geri_bildirim (
    user_id     UUID        NOT NULL,                     -- auth'taki sub (başka DB; FK yok)
    menu_id     UUID        NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    tur         TEXT        NOT NULL CHECK (tur IN ('begen', 'begenme')),
    neden       TEXT        CHECK (neden IN ('uzak', 'pahali', 'mutfak', 'gittim')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, menu_id),
    CHECK (tur = 'begenme' OR neden IS NULL)              -- "daha çok böyle"nin nedeni olmaz
);

-- recommend_for_user: kullanıcının son 30 günlük geri bildirimleri (+ kalıcı 'gittim').
CREATE INDEX idx_oneri_gb_kullanici_zaman ON oneri_geri_bildirim (user_id, created_at DESC);

-- migrate:down
DROP TABLE IF EXISTS oneri_geri_bildirim;
