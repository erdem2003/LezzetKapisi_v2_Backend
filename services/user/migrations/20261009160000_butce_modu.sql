-- #33 Bütçe modu ("öğrenci modu") — kullanıcı seçimi 2026-10-09: Keşfet'te anahtar + üst fiyat.
--
-- NEDEN ayrı tablo (users'a sütun değil): users'ın PATCH akışı tüm alanları birlikte yazıyor
-- (update_user); kalıcı bir MOD tercihini o akışa karıştırmak her profil güncellemesinde onu da
-- taşımayı gerektirirdi. Satır yoksa mod kapalı.
-- Okuyanlar: mobil (Keşfet hapı), Chef (chef-baglam → "≤ X TL" kuralı).

-- migrate:up
CREATE TABLE butce_modu (
    user_id     UUID        PRIMARY KEY,
    acik        BOOLEAN     NOT NULL DEFAULT false,
    ust_fiyat   INTEGER     NOT NULL DEFAULT 150 CHECK (ust_fiyat BETWEEN 20 AND 5000),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE IF EXISTS butce_modu;
