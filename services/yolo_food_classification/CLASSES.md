# YOLO Food Classification — Sınıflar (food_categories seed referansı)

Model `best.pt` **22 sınıf** içerir. Servis, güveni eşiğin üstündeki tespitler için
`food_id = YOLO cls + 1` döndürür → `menu_db.food_categories` tablosu bununla **hizalıdır**.

Bu liste, Menu servisi gelince `food_categories` tablosunu seed etmek için kullanılacak.

| food_id (cls+1) | food_name |
|---:|---|
| 1 | patates_kizartmasi |
| 2 | bulgur_pilavi |
| 3 | balik |
| 4 | gozleme |
| 5 | hamburger |
| 6 | iskender |
| 7 | karniyarik |
| 8 | kisir |
| 9 | kofte |
| 10 | kumpir |
| 11 | kunefe |
| 12 | kuru_fasulye |
| 13 | lahmacun |
| 14 | manti |
| 15 | menemen |
| 16 | mihlama |
| 17 | pide |
| 18 | pirinc_pilav |
| 19 | pizza |
| 20 | sekerpare |
| 21 | tulumba_tatlisi |
| 22 | yaprak_sarma |

## Menu servisi için hazır seed (food_categories tablosu oluşunca çalıştırılacak)

```sql
INSERT INTO food_categories (food_id, food_name) VALUES
 (1,'patates_kizartmasi'),(2,'bulgur_pilavi'),(3,'balik'),(4,'gozleme'),
 (5,'hamburger'),(6,'iskender'),(7,'karniyarik'),(8,'kisir'),
 (9,'kofte'),(10,'kumpir'),(11,'kunefe'),(12,'kuru_fasulye'),
 (13,'lahmacun'),(14,'manti'),(15,'menemen'),(16,'mihlama'),
 (17,'pide'),(18,'pirinc_pilav'),(19,'pizza'),(20,'sekerpare'),
 (21,'tulumba_tatlisi'),(22,'yaprak_sarma')
ON CONFLICT (food_id) DO NOTHING;
```
