---
name: yuk-testi
description: Lezzet Kapısı v2'nin performansını sayıyla ispatlama protokolü — k6/Locust ile uç bazlı yük testi (p50/p95/p99, hata oranı), Redis cache'in açık/kapalı A/B karşılaştırması, Redis Streams worker'larının işlem hızı (1000 event bırak, kuyruk ne kadar sürede boşalıyor, replika iki katına çıkınca ne oluyor) ve kuyruk derinliği metriği. "Yük testi", "p95", "kaç istek kaldırıyor", "cache ne kazandırıyor", "worker ne kadar hızlı", "kuyruk derinliği", "ölçekleniyor mu", "benchmark", "prometheus", "grafana" gibi her istekte MUTLAKA bu skill'i kullan. Mimari kararların ölçülmüş olması, anlatılmış olmasından ağır basar.
---

# Yük Testi ve Ölçüm Protokolü

Bu projede mimari kararlar (iki ayrı Redis, cache-aside, event-driven worker) **anlatıldı**
ama **ölçülmedi**. Sunumda "p95 gecikme 180 ms" demek, on slayt mimari şemadan daha çok iş görür.

Bu depoda bir kez ölçüm yapıldı (C2, SMTP'yi kuyruğa taşıma) ve **beklenti yanlış çıktı** —
tam da bu yüzden değerliydi. Tahmini rapora yazma; ölç.

---

## 0. Ölçmeden önce: neyi iddia ediyorsun?

Her ölçüm bir **hipotezle** başlar ve hipotez yazılı olur:

> "Cache açıkken `/business-api/businesses/curated` p95'i, kapalıyken olduğundan
> en az 3 kat düşüktür."

Hipotezsiz ölçüm sayı yığınıdır. Sonuç hipotezi çürütürse **onu yaz** — en değerli çıktı odur.

---

## 1. Zemini sabitle (yoksa sayılar karşılaştırılamaz)

- Nereye vuruyorsun: **gateway (8080)** üzerinden. Servis portuna doğrudan vurmak gerçek
  yolu ölçmez ve rate-limit katmanını atlar.
- ⚠️ NGINX'te rate-limit **açık**: genel `10r/s` (burst 20), `/auth/` `1r/s` (burst 5),
  `/chatbot/` ve `/food-classification/` burst 5. Yük testinde 429 görürsen bu normaldir —
  ya sınırı geçici yükselt ya da 429'u ayrı raporla. **Sınırı kaldırıp unutma.**
- Veri hacmini yaz: kaç işletme, kaç yorum, kaç yıldız. Boş veritabanında ölçülen p95 bir şey ifade etmez.
  Gerekirse `generate_series` ile sentetik veri üret.
- Çalıştıran makine ve mod: host'ta uvicorn mu, compose mu? İkisi aynı sayıyı vermez.
- ⚠️ `kavramla` projesi 5433/6379'u tutuyor olabilir — ölçümden önce durdur.

---

## 2. HTTP yük testi

Araç: **k6** (tek ikili dosya, JS senaryo) ya da Locust (Python). k6 öner.

Senaryo dosyaları `scripts/load/` altına. Ölçülecek uçlar — okuma ağırlıklı ve gerçekten
kullanılanlar:

| Uç | Neden |
|----|-------|
| `GET /business-api/businesses/curated` | Cache'li, ana akışın kalbi |
| `GET /business-api/nearby?lat=&lng=&radius=` | PostGIS, cache'lenmiyor — en pahalı okuma |
| `GET /business-api/businesses/{id}` | Cache'li profil + taze sayaç bindirmesi |
| `GET /menu-api/menu?business_id=` | Cache'li liste |
| `POST /business-api/{id}/star` | Yazma + event yayını |

Raporlanacaklar: **p50 / p95 / p99**, istek/sn, hata oranı, 429 sayısı, eşzamanlı kullanıcı.

```
| Uç | VU | istek/sn | p50 | p95 | p99 | hata |
```

---

## 3. Cache A/B — projenin en anlatılabilir ölçümü

Aynı senaryo iki kez:

1. **Cache açık** (bugünkü hâl).
2. **Cache kapalı** — cache Redis'i durdur ya da `cache.get_json` devre dışı bırakılsın.
   `shared/cache.py` best-effort yazılmış: cache erişilemezse servis çalışmaya devam eder,
   yani Redis'i durdurmak temiz bir A/B kolu verir.

Sonuç tablosu p95 ve DB sorgu sayısıyla birlikte verilir. Kazanç küçük çıkarsa
**neden küçük olduğunu** yaz (veri az, TTL kısa, sayaçlar zaten cache'lenmiyor).

> Hatırlatma: `*_stats` sayaçları **bilerek** cache'lenmiyor. Cache kazancı yalnızca
> sabit veride (profil, liste, `geo:cities`) beklenir — bu ölçümün beklentisi de o olmalı.

---

## 4. Worker / kuyruk ölçümü (mimarinin kendini ispatladığı yer)

1. Kuyruğa **1000 event** bırak (`stream:star`'a XADD ile, `{source, target_id}` formatında).
2. `XLEN stream:star` ve consumer group `pending` sayısını zaman içinde örnekle.
3. Ölç: kuyruk kaç saniyede boşaldı → **event/sn**.
4. Rating Worker replikasını **ikiye çıkar**, aynı testi tekrarla. Consumer group yükü
   paylaştırdığı için süre yaklaşık yarıya inmeli — inmiyorsa darboğaz worker değil,
   çağırdığı `internal/recompute-stats` ucudur; bunu ayrıca söyle.
5. **İzolasyonu da ölç:** test sırasında `stream:mail` ve `stream:comment` uzunluğu değişmemeli.
   "Her worker yalnızca kendi stream'ini okur" iddiasının sayısal kanıtı budur.

Bonus: bir işi kasten bozup **DLQ**'ya düştüğünü göster (`python -m scripts.dlq`).
5 denemeden sonra `stream:*:dlq`'ya taşınıyor — dayanıklılığın somut kanıtı.

---

## 5. Sürekli metrik (isteğe bağlı ama ucuz)

- `prometheus-fastapi-instrumentator` ile uçlar tek satırda enstrümante edilir.
- **Asıl değerli metrik `XLEN stream:*`** — hem Grafana panosu olur hem Faz 6'daki HPA sinyali.
- Pano kurulacaksa `dagitim-devops` ajanına devret; bu skill ölçümü üretir, altyapıyı değil.

---

## 6. Bitirme kontrolü

- [ ] Hipotez yazıldı, sonuç hipotezi doğruladı **ya da** çürüttü — ikisi de raporlandı.
- [ ] Zemin bilgisi var: veri hacmi, çalışma modu (host/compose), makine, rate-limit durumu.
- [ ] p50/p95/p99 + hata oranı + 429 sayısı tabloda.
- [ ] Cache A/B iki kol da aynı senaryoyla ölçüldü.
- [ ] Worker throughput ve replika ×2 sonucu var; stream izolasyonu doğrulandı.
- [ ] Geçici olarak gevşetilen rate-limit **geri alındı**.
- [ ] Senaryo dosyaları `scripts/load/` altında, tekrar çalıştırılabilir.
- [ ] Sayılar `README.md`'ye işlendi; `hafiza-senkron` ile `RAKIP_ANALIZI.md`'ye not düşüldü.

---

## Sık yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Servis portuna doğrudan vurmak | Gateway ve rate-limit ölçüm dışı kalır, gerçek yol ölçülmez |
| Rate-limit'i unutup 429'ları hata sanmak | "Sistem çöktü" yanılgısı |
| Boş veritabanında ölçmek | Her sorgu bedava görünür, cache kazancı sıfır çıkar |
| Ortalama (mean) raporlamak | Kuyruk davranışı gizlenir; **p95/p99** yazılır |
| Cache A/B'yi farklı veriyle yapmak | İki kol karşılaştırılamaz |
| Worker testinde `internal` ucu ölçmemek | Darboğaz yanlış yere atfedilir |
| Rate-limit'i gevşetip geri almamak | Üretim ayarı sessizce zayıflar |
| Ölçüm sonucunu dosyaya yazmamak | Bir hafta sonra hiç kimse sayıyı hatırlamaz |
