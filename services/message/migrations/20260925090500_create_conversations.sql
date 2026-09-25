-- Message servisi — sohbet ve mesaj katmanı (Faz 8 / F3-F6).
--
-- Neden bu tasarım:
--  • İKİ SOHBET TÜRÜ tek tabloda: 'dm' (iki kullanıcı, arkadaşlık şartı) ve 'business'
--    (kullanıcı ↔ işletme). Ayrı iki tablo, "sohbet listem" ekranını her açılışta
--    UNION'a mahkûm ederdi; tür ayrımı CHECK + kısmi indekslerle korunuyor.
--  • dm'de çift daima sıralı (user_low < user_high) — friendships ile aynı kural,
--    aynı sebep: tek satır, tek doğruluk.
--  • Mesaj METNİ hesap silinince DURUR, kimlik silinir (KVKK kararı): sender_anonymized.
--    Karşı tarafın sohbet geçmişi delik deşik olmasın diye.
--  • İşletme engellemesi burada (message_db): engel mesaj akışının kuralıdır, işletme
--    profilinin değil. Böylece business servisi düşse bile engel uygulanmaya devam eder.

-- migrate:up

CREATE TABLE conversations (
    conversation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind            TEXT NOT NULL CHECK (kind IN ('dm', 'business')),
    -- dm: iki kullanıcı (sıralı). business: user_low = kullanıcı, user_high NULL.
    user_low        UUID NOT NULL,
    user_high       UUID,
    business_id     UUID,                               -- yalnız kind='business'
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Sohbet listesini sıralamak için; her mesajda güncellenir (liste sorgusu
    -- messages'a JOIN atmasın diye bilinçli denormalizasyon).
    last_message_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (kind = 'dm'       AND user_high IS NOT NULL AND business_id IS NULL AND user_low < user_high)
        OR
        (kind = 'business' AND user_high IS NULL     AND business_id IS NOT NULL)
    )
);

-- Aynı iki kişi arasında ikinci bir dm açılamaz.
CREATE UNIQUE INDEX idx_conversations_dm
    ON conversations (user_low, user_high)
    WHERE kind = 'dm';

-- Aynı kullanıcı ile aynı işletme arasında ikinci bir sohbet açılamaz.
CREATE UNIQUE INDEX idx_conversations_business
    ON conversations (user_low, business_id)
    WHERE kind = 'business';

-- "Sohbetlerim" ekranı: kullanıcının sohbetleri, en son konuşulan üstte.
CREATE INDEX idx_conversations_user_low  ON conversations (user_low, last_message_at DESC);
CREATE INDEX idx_conversations_user_high ON conversations (user_high, last_message_at DESC);
-- İşletme panelindeki "Mesajlar" listesi.
CREATE INDEX idx_conversations_business_side ON conversations (business_id, last_message_at DESC)
    WHERE kind = 'business';

CREATE TABLE messages (
    message_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    sender_id       UUID NOT NULL,                      -- kullanıcı ya da işletme (JWT sub)
    sender_role     TEXT NOT NULL CHECK (sender_role IN ('user', 'business')),
    -- 'text' dışındaki türlerde body kısa bir başlık, ref_id paylaşılan kaydın kimliği.
    kind            TEXT NOT NULL DEFAULT 'text'
                        CHECK (kind IN ('text', 'business_card', 'menu_card')),
    ref_id          UUID,                               -- business_id / menu_id (kart paylaşımı)
    body            TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- KVKK: gönderen hesabı silindi. Metin kalır, kimlik gösterilmez.
    sender_anonymized BOOLEAN NOT NULL DEFAULT false,
    CHECK (kind = 'text' OR ref_id IS NOT NULL)
);

-- Sohbet ekranı imleçli sayfalama yapar (?before=): OFFSET yok, bu indeks var.
CREATE INDEX idx_messages_conversation ON messages (conversation_id, created_at DESC);
-- KVKK silme akışı gönderenin tüm mesajlarını bulur.
CREATE INDEX idx_messages_sender ON messages (sender_id) WHERE sender_anonymized = false;

CREATE TABLE conversation_reads (
    conversation_id UUID NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    reader_id       UUID NOT NULL,                      -- kullanıcı ya da işletme
    last_read_at    TIMESTAMPTZ NOT NULL DEFAULT now(), -- bu ana kadar okundu
    PRIMARY KEY (conversation_id, reader_id)
);

CREATE TABLE business_blocks (
    business_id UUID NOT NULL,
    user_id     UUID NOT NULL,
    reason      TEXT CHECK (reason IS NULL OR char_length(reason) <= 300),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, user_id)
);

CREATE TABLE message_reports (
    report_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id  UUID NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL,
    reason      TEXT NOT NULL CHECK (char_length(reason) BETWEEN 3 AND 300),
    status      TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'reviewed', 'removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Aynı kişi aynı mesajı iki kez bildiremez (iki kayıt = şişmiş kuyruk).
CREATE UNIQUE INDEX idx_message_reports_uniq ON message_reports (message_id, reporter_id);
-- Admin moderasyon kuyruğu: bekleyenler, eskiden yeniye.
CREATE INDEX idx_message_reports_status ON message_reports (status, created_at);

-- migrate:down

DROP TABLE IF EXISTS message_reports;
DROP TABLE IF EXISTS business_blocks;
DROP TABLE IF EXISTS conversation_reads;
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS conversations;
