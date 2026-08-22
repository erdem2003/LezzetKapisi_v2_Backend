# Ölçümler (#40) — 2026-08-22

> Bu dosyanın amacı mimari kararları **anlatmak** değil **ispatlamak**. İki hipotezden
> **biri çürüdü** ve ölçüm iki gerçek hata ortaya çıkardı — bu sayfanın asıl değeri orada.

## Zemin

| | |
|---|---|
| Nereye vuruldu | **Gateway (:8080)** — servis portuna doğrudan vurmak gerçek yolu ölçmez |
| Çalışma modu | docker compose (16 konteyner, `mem_limit`'ler etkin) |
| Veri hacmi | **5007 işletme · 130.008 yıldız · 35.011 yorum · 20.005 menü öğesi** (`scripts/load/seed.py`) |
| Eşzamanlı kullanıcı | 20 VU, uç başına 10 sn |
| Rate limit | Ölçüm için **geçici olarak** 10r/s → 2000r/s; ölçüm sonrası **geri alındı** |
| Araç | `scripts/load/yuk.py` (httpx + asyncio). k6 bu makinede kurulu değil; ölçümü kuruluma bağlamak ölçümü hiç yapmamakla biterdi |

Tekrar üretmek için:
```bash
python -m scripts.load.seed                 # zemin verisi
python -m scripts.load.yuk --vu 20 --sure 10
python -m scripts.load.kuyruk --adet 1000
```

---

## 1. Okuma uçları (cache açık)

| Uç | VU | istek/sn | p50 | p95 | p99 | hata |
|----|----|---------:|----:|----:|----:|-----:|
| `/business-api/businesses/curated?kind=top_rated` | 20 | 172 | 86 ms | 277 ms | 562 ms | 0 |
| `/business-api/nearby` (PostGIS) | 20 | 151 | 101 ms | 296 ms | 467 ms | 0 |
| `/geo/cities` | 20 | 196 | 78 ms | 235 ms | 391 ms | 0 |
| `/business-api/businesses/search` | 20 | 146 | 101 ms | 328 ms | 543 ms | 0 |

En pahalı okuma beklendiği gibi **`nearby`** (PostGIS `ST_DWithin` + `ST_Distance`,
cache'lenmiyor) — ama fark küçük: GIST indeksi işini yapıyor.

---

## 2. Cache A/B — **hipotez ÇÜRÜDÜ**

> **Hipotez:** "Cache açıkken p95, kapalıyken olduğundan en az 3 kat düşüktür."

| Uç | p95 **cache açık** | p95 **cache kapalı** | Kazanç |
|----|-----:|-----:|---:|
| curated | 277 ms | 297 ms | %7 |
| nearby | 296 ms | 282 ms | **−%5** |
| cities | 235 ms | 208 ms | **−%11** |
| search | 328 ms | 273 ms | **−%17** |

**Cache ölçülebilir bir kazanç sağlamıyor; bazı uçlarda kapalıyken daha hızlı.**
Sebepleri (tahmin değil, tasarımdan çıkan):

1. **Sayaçlar bilerek cache'lenmiyor.** `business_stats` her istekte taze okunuyor
   (`_attach_stats`). Yani cache profili kurtarsa bile **DB'ye yine gidiliyor** —
   iki sorgudan biri kalkıyor, karşılığında bir Redis gidiş-dönüşü ekleniyor.
2. **Sorgular zaten ucuz.** İndeksler yerinde ve Postgres'in kendi sayfa önbelleği
   sıcak; 5000 satırlık bir tabloda indeksli okuma zaten milisaniyeler sürüyor.
3. **Redis bir ağ atlaması ekliyor.** Docker/WSL2 ağında bu atlama, kazandırdığı
   sorgudan pahalı olabiliyor.

**Ne yapmalı:** cache'i kaldırmak için erken — asıl kazancı veri büyüdüğünde ve
`geo:cities` gibi **hiç değişmeyen** veride gösterir. Ama "Redis koyduk, hızlandı"
demek bu ölçümden sonra **dürüst olmaz**. Doğru cümle şu: *"Cache okuma yolunu
DB'den yalıtıyor; bu ölçekte gecikme kazancı yok, dayanıklılık kazancı var."*

---

## 3. Worker ölçeklenmesi — **hipotez DOĞRULANDI**

> **Hipotez:** Rating Worker replikası ikiye çıkınca 1000 event'lik kuyruk yaklaşık
> yarı sürede boşalır (Consumer Group yükü paylaştırır).

| Replika | 1000 event | event/sn | Hızlanma |
|--------:|-----------:|---------:|---------:|
| 1 | 10.1 sn / 9.1 sn | 99 / 110 | 1.00x |
| 2 | 4.0 sn / 3.6 sn | 247 / 275 | **2.50x / 2.51x** |

İki bağımsız koşum, iki kez **2.5x** — beklenenden (2x) biraz daha iyi; tek worker'da
ağ gidiş-dönüşü beklerken boşta kalan süre ikinci worker tarafından dolduruluyor.

### Stream izolasyonu (sayısal kanıt)

Test boyunca **1000 event `stream:star`'a bırakıldı**; `stream:mail` ve
`stream:comment` uzunlukları **hiç değişmedi**. "Her worker yalnızca kendi stream'ini
okur" iddiasının kanıtı budur — Rating Worker mail işlerine hiç dokunmadı.

---

## 4. Ölçümün ortaya çıkardığı ÜÇ HATA

Yük testinin asıl getirisi bunlar; hiçbiri fonksiyonel testlerle görünmüyordu.

### (a) Cache Redis düşünce tüm site kilitleniyordu — **düzeltildi**

`redis.from_url` **timeout'suz** kuruluyordu. Cache Redis durdurulunca bağlantı
denemesi TCP zaman aşımına kadar asıldı: `/geo/cities` p95 **30.086 ms**, **%100 hata**.
Modülün "best-effort, hata yutulur" sözü kâğıt üzerinde doğruydu ama işlemiyordu —
*hata gelmiyordu ki yutulsun.*

Timeout eklenince kilitlenme bitti ama her istek yine ~1-2 sn kaybediyordu
(p50 **2.022 ms**). Kalıcı çözüm **devre kesici**: 3 ardışık hatadan sonra 10 saniye
boyunca Redis'e hiç dokunulmuyor.

| /geo/cities, cache Redis KAPALI | p50 | hata |
|---|---:|---:|
| Önce (timeout yok) | 30.061 ms | %100 |
| Timeout eklendi | 2.022 ms | %100 |
| **+ devre kesici** | **69 ms** | **0** |

> Bir **cache** kesintisinin **tam** kesintiye dönüşmesi, `shared/ratelimit.py`'nin
> fail-open gerekçesinde uyardığı şeyin ta kendisiydi.

### (b) Worker'lar hiç ölçeklenemiyordu — **düzeltildi**

`docker-compose.yaml`'da worker'ların `container_name`'i sabitti. Docker sabit adlı bir
servisten ikinci kopya açamaz:

```
WARNING: The "rating-worker" service is using the custom container name
"lezzet-rating-worker". Remove the custom name to scale the service
```

İlk "replika ×2" ölçümü bu yüzden **sessizce tek worker'la** koştu ve `0.96x` verdi.
Ölçüm değil, kurulum yanlıştı. `container_name` kaldırıldı → gerçek ölçeklenme
(2.5x) ancak bundan sonra ölçülebildi. **#41 (HPA) bu düzeltme olmadan çalışmazdı.**

### (c) Ölçümün kendisi yanlıştı — **düzeltildi**

Kuyruk boşalması yalnız `XPENDING` ile izleniyordu. `pending` = "okundu ama
ACK'lenmedi"; XADD'den hemen sonra worker daha okumadığı için **0** döner ve ölçüm
"kuyruk boşaldı" sanıp anında biterdi (1000 event **2.2 sn**'de "işlendi" göründü).
Doğru gösterge **`lag + pending`**. Ayrıca replika değişiminde kapatılan worker'ın
PEL artığı bir sonraki koşuma sızıp **"21x hızlanma"** gibi inanılmaz sonuç üretti;
her koşum öncesi zemin sıfırlanıyor.

---

## Bilinen ölçüm sınırları

- Tek makine, Docker Desktop/WSL2 → mutlak sayılar üretim donanımını temsil etmez;
  **karşılaştırmalar** (A/B, replika) anlamlı, mutlak p95 değil.
- httpx tabanlı üretici k6 kadar hassas zamanlama vermez.
- 20 VU makinenin sınırı değil; doygunluk noktası aranmadı.
- Yazma yolu ölçülmedi (event üretir, kuyruk ölçümünü kirletir).
