-- Menu servisi — food_categories seed'i. Kaynak: YOLO best.pt model.names (22 sınıf).
-- food_id = YOLO cls + 1. Yeniden çalıştırılabilir (ON CONFLICT DO NOTHING).

-- migrate:up

INSERT INTO food_categories (food_id, food_name) VALUES
 (1,'patates_kizartmasi'),(2,'bulgur_pilavi'),(3,'balik'),(4,'gozleme'),
 (5,'hamburger'),(6,'iskender'),(7,'karniyarik'),(8,'kisir'),
 (9,'kofte'),(10,'kumpir'),(11,'kunefe'),(12,'kuru_fasulye'),
 (13,'lahmacun'),(14,'manti'),(15,'menemen'),(16,'mihlama'),
 (17,'pide'),(18,'pirinc_pilav'),(19,'pizza'),(20,'sekerpare'),
 (21,'tulumba_tatlisi'),(22,'yaprak_sarma')
ON CONFLICT (food_id) DO NOTHING;

-- migrate:down

DELETE FROM food_categories;
