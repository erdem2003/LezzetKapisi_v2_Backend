-- #35 — Isletme kampanya/duyurusu ("bugun 18:00'e kadar %20").
--
-- NEDEN business_db: kampanya isletmenin verisi ve isletme sayfasiyla BIRLIKTE okunuyor.
--
-- NEDEN AYRI TABLO (businesses'a sutun degil): bir isletmenin AYNI ANDA birden cok
-- kampanyasi olabilir ve her birinin kendi suresi var. Sutun olsaydi tek kampanya
-- ile sinirli kalirdik ve gecmis kampanyalar kaybolurdu.

-- migrate:up
CREATE TABLE campaigns (
    campaign_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    title       TEXT NOT NULL CHECK (length(title) BETWEEN 3 AND 120),
    body        TEXT CHECK (body IS NULL OR length(body) <= 500),
    starts_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- expires_at ZORUNLU: suresiz kampanya, unutulmus kampanyadir. Akista aylarca
    -- duran olu duyurular hem kullaniciyi yanıltir hem akisi coplestirir.
    expires_at  TIMESTAMPTZ NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_at > starts_at)
);

-- SICAK SORGU: "su an yayinda olan kampanyalar". Kismi indeks KURULAMAZ
-- (now() immutable degil) -> bilesik indeks; sorgu expires_at'e gore filtreliyor.
CREATE INDEX idx_campaigns_active ON campaigns (business_id, expires_at DESC);
-- Akis icin: tum isletmelerin aktif kampanyalari, en yeni once
CREATE INDEX idx_campaigns_feed ON campaigns (expires_at DESC, created_at DESC);

-- migrate:down
DROP TABLE IF EXISTS campaigns;
