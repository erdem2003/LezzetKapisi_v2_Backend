-- Test raporu 2026-11-24 #4 — KVKK / Kullanim Kosullari onayinin kaydi.
--
-- Kayit ekraninda "okudum" kutusu isaretlenmeden hesap acilmiyordu, ama bu yalniz
-- istemcide bir dugme kilidiydi: sunucuda "bu hesap su tarihte su METIN SURUMUNU
-- onayladi" diye bir iz yoktu. Metin degistiginde kimin hangi surumu gordugu da
-- bilinemiyordu.
--
-- NEDEN AYRI TABLO (credentials'a sutun degil): metin surumlenir. Yeni surum yayinlaninca
-- eski onay silinmez, yenisi EKLENIR — bir gunluk (append-only), son durum degil.
-- Desen device_tokens ile ayni: hesaba bagli, hesap silinince CASCADE ile gider
-- (KVKK: silinen hesabin onay kaydini tutmak icin ayrica bir dayanak yok).

-- migrate:up
CREATE TABLE yasal_onaylar (
    id            BIGSERIAL PRIMARY KEY,
    credential_id UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
    belge         TEXT NOT NULL CHECK (belge IN ('kvkk', 'kullanim')),
    surum         TEXT NOT NULL CHECK (length(surum) BETWEEN 1 AND 32),   -- ornek: '2026-10-09'
    onay_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- "Bu hesabin en son onayladigi surum" sorgusu
CREATE INDEX idx_yasal_onaylar_credential ON yasal_onaylar (credential_id, belge, onay_at DESC);

-- migrate:down
DROP TABLE IF EXISTS yasal_onaylar;
