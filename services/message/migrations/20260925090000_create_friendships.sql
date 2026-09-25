-- Message servisi — arkadaşlık katmanı (Faz 8 / F2).
--
-- Neden bu tasarım:
--  • friendships'te çift TEK SATIR tutulur ve daima sıralıdır (user_low < user_high).
--    İki satır (A→B, B→A) tutmak "arkadaş mıyız" sorusunu iki kat pahalı ve tutarsızlığa
--    açık hâle getirirdi (bir satır silinip diğeri kalabilir).
--  • KULLANICILAR ARASI ENGELLEME YOK (ürün kararı): arkadaşlıktan çıkarma var. Çıkarılan
--    kişi yeniden istek gönderebilir ama istek alıcıya GÖRÜNMEZ — ignored_requesters.
--    "Engellendin" bilgisi hiç kimseye sızmaz; taciz de kapıdan giremez.
--  • user_id'ler auth_db.credentials.id (= JWT sub) ile aynıdır; CROSS-DB FK YOKTUR,
--    ilişki uygulama düzeyinde kurulur (users tablosundaki desenin aynısı).

-- migrate:up

CREATE TABLE friend_requests (
    request_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    from_user    UUID NOT NULL,                         -- isteği gönderen (JWT sub)
    to_user      UUID NOT NULL,                         -- isteği alan
    status       TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'accepted', 'rejected', 'cancelled')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    responded_at TIMESTAMPTZ,                           -- kabul/ret/iptal anı
    CHECK (from_user <> to_user)                        -- kendine istek gönderilemez
);

-- Aynı kişiye AYNI ANDA iki bekleyen istek olamaz. Kısmi indeks: geçmiş (kabul/ret)
-- kayıtları saklanmaya devam eder, yalnızca 'pending' benzersizdir.
CREATE UNIQUE INDEX idx_friend_requests_pending
    ON friend_requests (from_user, to_user)
    WHERE status = 'pending';

-- "Gelen istekler" ve "gönderdiğim istekler" ekranlarının sorguları.
CREATE INDEX idx_friend_requests_to   ON friend_requests (to_user, status, created_at DESC);
CREATE INDEX idx_friend_requests_from ON friend_requests (from_user, status, created_at DESC);

CREATE TABLE friendships (
    user_low   UUID NOT NULL,                           -- LEAST(a, b)
    user_high  UUID NOT NULL,                           -- GREATEST(a, b)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_low, user_high),
    CHECK (user_low < user_high)                        -- sıralama garantisi
);

-- "Arkadaşlarım" iki yönden de sorulur: (user_low) PK ile, (user_high) bu indeksle.
CREATE INDEX idx_friendships_high ON friendships (user_high);

CREATE TABLE ignored_requesters (
    owner_id   UUID NOT NULL,                           -- listeyi tutan kişi
    ignored_id UUID NOT NULL,                           -- istekleri sessizce süzülen kişi
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, ignored_id),
    CHECK (owner_id <> ignored_id)
);

-- migrate:down

DROP TABLE IF EXISTS ignored_requesters;
DROP TABLE IF EXISTS friendships;
DROP TABLE IF EXISTS friend_requests;
