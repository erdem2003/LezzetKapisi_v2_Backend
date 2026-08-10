-- Menu servisi — food_categories: yemek kategori sözlüğü (YOLO cls ile hizalı).
-- food_id = YOLO sınıfı + 1. menu_items.category_ids bu id'lere işaret eder (dizi; element-FK YOK).
-- Statik/az değişen referans → Redis'te cache'lenecek (geo deseni).

-- migrate:up

CREATE TABLE food_categories (
    food_id   INTEGER PRIMARY KEY,   -- YOLO cls + 1 (best.pt ile hizalı)
    food_name TEXT NOT NULL          -- "kofte", "pide", ...
);

-- migrate:down

DROP TABLE IF EXISTS food_categories;
