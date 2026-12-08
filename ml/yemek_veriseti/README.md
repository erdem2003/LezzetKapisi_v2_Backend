# Yemek veri seti (YOLO v1 — 34 sınıf)

`services/yolo_food_classification/best.pt` modelini 22 sınıftan 34 sınıfa genişletmek
için eğitim verisini hazırlayan betikler. Model **nesne tespiti (detect)** olarak kalır:
bir fotoğrafta birden çok yemek olabilir (ör. döner + lahmacun).

## Dosyalar

| Dosya | Görev |
|---|---|
| `siniflar.yaml` | 34 hedef sınıf. Sıra = YOLO indeksi, `food_id = indeks + 1`. **Sıra asla değişmez**; yeni sınıf sona eklenir. |
| `kaynaklar.yaml` | Roboflow Universe kaynak setleri + yerel `food8` (eski modelin verisi). |
| `esleme.yaml` | Kaynak etiket → hedef sınıf eşlemesi (normalize adlarla). |
| `indir.py` | Adım 1 — Universe setlerini `ham/` altına YOLOv8 formatında indirir. |
| `analiz.py` | Adım 2 — etiket sayımı, eşlenmemiş etiketler → `rapor/analiz.md`. |
| `birlestir.py` | Adım 3 — eşleme + kopya ayıklama + sızıntısız bölme → `birlesik/` + `rapor/birlesik.md`. |

`ham/` ve `birlesik/` git'e girmez.

## Çalıştırma

```bash
pip install -r ml/yemek_veriseti/requirements.txt
# Backend kökündeki .env'e: ROBOFLOW_API_KEY=...

cd ml/yemek_veriseti
python indir.py        # ~45k görsel, birkaç GB
# Eski food-8 setini Drive'dan indirip ham/food8/ altına koy (data.yaml + train/valid/test)
python analiz.py       # rapor/analiz.md -> "Eşlenmemiş" listesini incele, esleme.yaml'ı tamamla
python birlestir.py    # birlesik/data.yaml hazır
```

Eğitim (Colab, GPU):

```bash
yolo detect train data=birlesik/data.yaml model=yolov8s.pt imgsz=640 epochs=150 patience=30 batch=16
```

Mevcut `best.pt`'den ince ayar da mümkün (`model=best.pt`); sınıf sayısı değiştiği için
tespit başlığı yeniden kurulur, gövde ağırlıkları korunur.

## Bilinen sınırlamalar

- **Eksik etiket gürültüsü:** Her kaynak yalnız kendi sınıflarını etiketlemiş. Örneğin bir
  döner setindeki fotoğrafta salata varsa etiketsizdir; model bunu "salata değil" diye
  öğrenebilir. Kaynak sayısı arttıkça etkisi azalır; v2'de otomatik etiketleme ile
  (YOLO-World / Roboflow Auto Label) eksik kutular tamamlanmalı.
- **Kopya ayıklama** yalnız birebir/çok yakın görselleri yakalar (dHash eşitliği).
- **Döner dürüm/porsiyon** aynı sınıftır; eğitim verisinde iki görünüm de bulunmalı.

## Lisans ve atıf (CC BY 4.0)

Tüm Universe kaynakları CC BY 4.0'dır; ticari kullanım serbest, **atıf zorunlu**.
Uygulamanın "Hakkında / Lisanslar" bölümüne eklenecek:

- Food-Detection — PoloPlus — https://universe.roboflow.com/poloplus/food-detection-ggdes
- Yemek_Tanima — YemekTanima — https://universe.roboflow.com/yemektanima/yemek_tanima-mxo08
- food detection_3 — bitirmedeneme — https://universe.roboflow.com/bitirmedeneme/food-detection_3
- food detection — abdulrahman — https://universe.roboflow.com/abdulrahman-5zzoy/food-detection-b5zgs
- Turk-15 — Trk15 — https://universe.roboflow.com/trk15/turk-15-gb2g6
- food — tubitak — https://universe.roboflow.com/tubitak-wgw7f/food-guqq1
- 2025 스마톤 Bounding boxing — KSY — https://universe.roboflow.com/ksy-u4uwm/2025-bounding-boxing
- burger — Salih nan — https://universe.roboflow.com/salih-nan/burger-fyla2
