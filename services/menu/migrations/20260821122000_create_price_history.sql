-- #24 — Zam takibi: menü öğesinin fiyat geçmişi.
--
-- NE İŞE YARAR: "Bu ürün son 3 ayda %62 zamlandı." · "Çankaya'da Adana dürüm
-- ortalaması 185 ₺; bu işletme %14 üstünde."
--
-- NEDEN AYRI TABLO: menu_items yalnızca GÜNCEL fiyatı tutar (SABİT profil, cache'lenir).
-- Geçmiş büyüyen bir seridir; profil satırına sığmaz ve profil cache'ini bozardı.
--
-- NEDEN TRIGGER DEĞİL UYGULAMA MANTIĞI:
--   Fiyat yalnızca TEK bir yoldan değişiyor (PATCH /menu-api/menu/{id}), yani
--   "arkadan yazan" bir yol yok. Trigger, veriyi değiştiren kodu okuyan birinin
--   göremediği gizli bir yan etki yaratır; ham SQL yazan bir projede bunu görünür
--   tutmak tercih edildi. (Toplu fiyat güncellemesi eklenirse trigger yeniden düşünülür.)
--
-- İLK SATIR: öğe oluşturulurken de yazılır (old_price NULL) → "başlangıç fiyatı"
-- serinin parçası olur, ilk zam yüzdesi doğru hesaplanır.

-- migrate:up

CREATE TABLE price_history (
    history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    menu_id    UUID NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    old_price  DOUBLE PRECISION,                      -- NULL = ilk kayıt (öğe yeni oluşturuldu)
    new_price  DOUBLE PRECISION NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- "bu öğenin son 3 aydaki değişimi" → menu_id + zaman sırası.
CREATE INDEX idx_price_history_menu ON price_history (menu_id, changed_at DESC);

-- migrate:down

DROP TABLE IF EXISTS price_history;
