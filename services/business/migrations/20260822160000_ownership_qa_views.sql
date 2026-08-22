-- #21 (dogrulanmis sahiplik) + #19 (soru-cevap) + #20 (populer saatler).
--
-- UCU BIR ARADA: hepsi business_db'de ve hicbiri digerinin onkosulu degil; ayri ayri
-- uygulamak uc migration calisması demekti.

-- migrate:up

-- ============ #21 — Dogrulanmis isletme sahipligi ============
-- NEDEN ONEMLI: #3 (moderasyon) ve #12 (panel) DOGRULANMAMIS sahiplik uzerinde
-- durursa anlamsiz — biri baskasinin isletmesini yonetiyor olabilir.
--
-- YONTEM: isletmenin KENDI e-postasina kod. Telefon SMS'i daha guclu olurdu ama
-- SMS saglayicisi (para + hesap) gerektiriyor; mail akisi (stream:mail + Mail Worker)
-- ZATEN VAR, yani kod gonderimi bedava.
ALTER TABLE businesses
    ADD COLUMN verified_at     TIMESTAMPTZ,
    ADD COLUMN verify_method   TEXT CHECK (verify_method IN ('email', 'phone', 'manual'));

CREATE TABLE business_verifications (
    business_id UUID PRIMARY KEY REFERENCES businesses(business_id) ON DELETE CASCADE,
    -- Kodun KENDISI degil SHA-256 HASH'i (email_verifications deseninin aynisi):
    -- veritabanina erisen biri kodu okuyup dogrulamayi gecemesin.
    code_hash   TEXT NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,   -- brute-force freni
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ============ #19 — Soru-Cevap ============
-- #1'in (statik profil) DINAMIK tamamlayicisi: profil alani olmayan her sorunun
-- cevabi buraya duser. Ayrica chatbot icin bedava RAG verisi uretir.
CREATE TABLE business_questions (
    question_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    asker_id    UUID NOT NULL,                        -- users.user_id; cross-db FK YOK
    question    TEXT NOT NULL CHECK (length(question) BETWEEN 5 AND 500),
    status      TEXT NOT NULL DEFAULT 'visible' CHECK (status IN ('visible', 'removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE business_answers (
    answer_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id UUID NOT NULL REFERENCES business_questions(question_id) ON DELETE CASCADE,
    answerer_id UUID NOT NULL,
    -- is_owner: cevaplayan ISLETMENIN KENDISI mi. Yazma aninda DONDURULUYOR, sorgu
    -- aninda hesaplanmiyor — isletme el degistirse bile "o gun isletme boyle demisti"
    -- bilgisi bozulmasin.
    is_owner    BOOLEAN NOT NULL DEFAULT false,
    answer      TEXT NOT NULL CHECK (length(answer) BETWEEN 1 AND 1000),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Isletme sayfasi: sorular, en yeni once. Kismi indeks: silinmisler yer tutmasin.
CREATE INDEX idx_questions_business ON business_questions (business_id, created_at DESC)
    WHERE status = 'visible';
-- Cevaplar: isletme cevabi ONCE (rozetli olan ust sirada gorunsun)
CREATE INDEX idx_answers_question ON business_answers (question_id, is_owner DESC, created_at);

-- ============ #20 — Populer saatler ============
-- ⚠️ BU ILGI YOGUNLUGU, GERCEK DOLULUK DEGIL. Etiketi oyle koyulacak; jurinin ilk
-- soracagi sey bu. Google check-in'den uretiyor, biz goruntulemeden — farki soylemek
-- ozelligi zayiflatmiyor, DURUST kiliyor.
--
-- NEDEN AYRI TABLO (count_clicks yeterli degil): count_clicks tek bir sayi, ZAMAN
-- bilgisi tasimiyor. "Cumartesi 20:00 yogun" demek icin zaman damgasi sart.
--
-- NEDEN TOPLULASTIRILMIS (her tik icin satir degil): ham tiklari saklamak hem
-- tabloyu sisirir hem de kullanicinin gezinme gecmisini tutmak demek olurdu — bunu
-- KVKK acisindan da istemiyoruz. Burada KIM oldugu HIC yazilmiyor.
CREATE TABLE business_view_stats (
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    dow         SMALLINT NOT NULL CHECK (dow BETWEEN 0 AND 6),    -- 0=Pazar
    hour        SMALLINT NOT NULL CHECK (hour BETWEEN 0 AND 23),
    views       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (business_id, dow, hour)
);

-- migrate:down
DROP TABLE IF EXISTS business_view_stats;
DROP TABLE IF EXISTS business_answers;
DROP TABLE IF EXISTS business_questions;
DROP TABLE IF EXISTS business_verifications;
ALTER TABLE businesses
    DROP COLUMN IF EXISTS verify_method,
    DROP COLUMN IF EXISTS verified_at;
