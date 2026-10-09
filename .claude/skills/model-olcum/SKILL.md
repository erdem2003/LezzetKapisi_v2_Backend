---
name: model-olcum
description: Lezzet Kapısı v2'deki yapay zekâ modellerinin başarısını ölçme protokolü — Türkçe BERT çok-etiketli sınıflandırıcı için etiket bazında precision/recall/F1, karışıklık matrisi, sınıflandırma eşiğinin (şu an 0.2, #38) F1'e göre optimize edilmesi; YOLO için mAP/precision/recall ve güven eşiği. "Modelin başarısı ne", "F1", "precision", "recall", "doğruluk", "karışıklık matrisi", "eşik kaç olmalı", "mAP", "modeli değerlendir", "jüri modeli sorarsa" gibi her istekte MUTLAKA bu skill'i kullan. Bu skill sayı üretmeden bitmez; "model iyi çalışıyor" bir cevap değildir.
---

# Model Ölçüm Protokolü

Bugün bu projede modelin ne kadar iyi olduğuna dair **tek bir sayı yok**. Jüri bunu
kesinlikle soracak ve "0.5 eşik kullandım" bir cevap değil — eşiğin neden 0.5 olduğu
sorulduğunda elde bir şey olmalı.

Bu skill'in tek çıktı ölçütü şu: **tablo hâlinde sayı.** Yorum, sayının altına yazılır.

---

## 0. Neyi ölçüyoruz?

| Model | Görev tipi | Doğru metrik | Yanlış metrik |
|-------|-----------|--------------|---------------|
| BERT (`services/nlp`) | **Çok-etiketli** sınıflandırma (8 etiket, bir yorum birden çok etiket alabilir) | Etiket bazında precision/recall/F1 + makro/mikro ortalama, Hamming loss | Düz "accuracy" — 8 etiketin çoğu 0 olduğu için %90'ı bedava gelir, **hiçbir şey söylemez** |
| YOLO (`services/yolo_food_classification`) | Nesne tespiti | mAP@0.5, sınıf bazında precision/recall | Tek bir "doğruluk" yüzdesi |

⚠️ **Çok-etiketli görevde accuracy raporlamak bu projedeki en kolay hata.** Dengesiz etiketlerde
(`kurye`, `eksik_urun` seyrek) yüksek accuracy modelin hiçbir şey öğrenmediğini de gösterebilir.

---

## 1. Test kümesini ayır (ve nasıl ayırdığını yaz)

- Eğitimde kullanılan veriyle ölçüm yapılmaz. Ayrı bir test kümesi yoksa bunu **açıkça söyle**
  ve elde ne varsa onunla ölç — ama raporda "eğitim verisinden ayrılmış N örnek" diye geçir.
- Etiket dağılımını **önce** çıkar: her etiketten kaç örnek var? Seyrek etiketin skoru
  gürültülüdür; raporda destek (support) sayısı olmadan F1 yazılmaz.
- Kaç örnekle ölçtüğünü her tabloda belirt. 40 örnekle çıkan 0.91 F1, 400 örnekle çıkan
  0.78'den daha zayıf bir iddiadır.

---

## 2. Ölçüm betiği

Betiği `scripts/` altına koy (`scripts/dlq.py` deseninde, `python -m scripts.<ad>` ile çalışsın).
Servisin kendisine dokunma — ölçüm ayrı bir araçtır, uç değildir.

Akış:

1. Test örneklerini yükle (metin + gerçek etiketler).
2. Metni **üretimdeki ile aynı** şekilde hazırla: `preprocess.clean_text`, `max_length=128`.
   Farklı hazırlarsan ölçtüğün şey üretimdeki model değildir.
3. Modelden **sigmoid olasılıklarını** al (eşiklenmiş etiketi değil) — eşik optimizasyonu
   için ham olasılık gerekiyor.
4. Eşiği uygula, tahmin matrisini kur.
5. `sklearn.metrics.classification_report(..., target_names=ETIKETLER, zero_division=0)` ve
   `multilabel_confusion_matrix` ile raporu üret.

**Etiket adları sırayla:** `hijyen · kurye · kotu_lezzet · porsiyon · eksik_urun ·
fiyat_problemi · genel_olumlu · belirsiz`. Bu sıra bir veri sözleşmesidir (bkz. `ai-katmani`).

Log/print çıktılarında **Türkçe karakter kullanma** (Windows cp1254 → `UnicodeEncodeError`).

---

## 3. Eşik optimizasyonu (asıl katkı burada)

Eşik tüm etiketler için **0.2** (2026-10-09, #38: 102 bağımsız örnek, 2 katlı çapraz doğrulama; `scripts/bert_olcum.py`). Önceki 0.5 bir varsayılandı.

1. 0.05 adımlarla 0.10–0.90 arasında tara.
2. **Her etiket için ayrı** en iyi F1 veren eşiği bul — `kurye` ile `genel_olumlu` aynı
   eşikte en iyi olmak zorunda değil.
3. İki senaryoyu karşılaştır: tek global eşik (en iyi hâli) vs etiket başına eşik.
4. Kazanç anlamlıysa **uygula ve gerekçesini yaz**; anlamsızsa 0.5'te kal ve
   *"taradık, 0.5 zaten optimuma yakındı"* de. İkisi de geçerli bir sonuçtur —
   ölçülmemiş olması geçerli değildir.

⚠️ Eşiği değiştirirsen `services/nlp/inference.py` ile birlikte **"hiçbiri geçmezse `[7]`"**
kuralının hâlâ çalıştığını doğrula; eşik yükseldikçe `belirsiz` oranı artar.

---

## 4. Raporlama biçimi

Sonucu şu üç parça hâlinde ver:

**(a) Etiket tablosu**

| Etiket | Precision | Recall | F1 | Destek |
|--------|-----------|--------|----|--------|
| hijyen | … | … | … | … |
| … | | | | |
| **Makro ort.** | | | | |
| **Mikro ort.** | | | | |

**(b) Zayıf etiketler ve nedeni** — hangi etiket düşük, veri azlığından mı yoksa
etiketler birbirine karıştığından mı (ör. `kotu_lezzet` ile `genel_olumlu` çelişkisi).

**(c) Eşik taraması** — seçilen eşik ve kazanç (önce/sonra makro F1).

Bu üç parça `README.md`'ye ve bitirme raporuna aynen girer.

---

## 5. YOLO tarafı

- Ultralytics'in kendi doğrulama akışı (`model.val()`) mAP@0.5 ve sınıf bazında
  precision/recall verir; ayrı betik yazmadan önce bunu dene.
- Üretimdeki eşik `conf > 0.5`; aynı tarama mantığını buraya da uygula.
- Dönüşteki `cls + 1` kaydırması **ölçümde değil, servis katmanında**. Ölçüm ham sınıf
  indeksleriyle yapılır, karşılaştırırken kaydırmayı iki kez uygulama.

---

## 6. Bitirme kontrolü

- [ ] Kaç örnekle ölçüldüğü ve test kümesinin nasıl ayrıldığı yazıldı.
- [ ] Etiket bazında P/R/F1 + destek tablosu var; **accuracy tek başına raporlanmadı**.
- [ ] Makro **ve** mikro ortalama ikisi de var.
- [ ] Eşik taraması yapıldı; sonuç (değişti/değişmedi) gerekçesiyle yazıldı.
- [ ] Eşik değiştiyse `services/nlp` güncellendi ve `python -m pytest` yeşil.
- [ ] Ölçüm betiği `scripts/` altında, tekrar çalıştırılabilir.
- [ ] Sayılar `README.md`'ye işlendi ve `hafiza-senkron` ile `RAKIP_ANALIZI.md`'ye not düşüldü.

---

## Sık yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Çok-etiketli görevde accuracy raporlamak | Anlamsız yüksek sayı; jüri sorunca savunulamaz |
| Eğitim verisiyle ölçmek | Skor şişer, gerçekte model daha kötü |
| Destek (support) sayısı yazmamak | Seyrek etiketin gürültülü F1'i gerçek sanılır |
| Metni üretimden farklı hazırlamak | Ölçülen model üretimdeki model değil |
| Eşiği ölçmeden değiştirmek | `belirsiz` oranı sessizce patlar |
| Sadece makro (ya da sadece mikro) ortalama vermek | Dengesiz veride tablonun yarısı gizlenir |
| Ölçümü servise uç olarak eklemek | Ölçüm bir araçtır; servis yüzeyi genişlemez |
| Log'da Türkçe karakter | `UnicodeEncodeError`, betik yarıda düşer |
