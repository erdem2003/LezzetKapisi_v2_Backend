# Faz 4 — Mühendislik vitrini (jüri tarafı)

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz3.md`
> **Durum ve mimari kararlar:** `DURUM.md`
>
> Bunlar kullanıcı görmez ama **jüri sorar**. Sunumda mimari kararların **ölçülmüş** olması,
> anlatılmış olmasından çok daha ağır basar.
>
> **Devir:** `dagitim-devops` + `k8s-dagitim` (#39, #41) · `yapay-zeka` + `model-olcum` (#38) ·
> `yuk-testi` skill'i (#40) · `backend-mikroservis` + `backend-dilim` (#42, #43, #44, #45).
> **Durum:** **7/8 ✅** · açık: **#38** BERT ölçümü (⬜ hiç başlanmadı, rapor bloklayıcı) · **Son güncelleme:** 2026-09-17

---

## Bu faz neden diğerlerinden farklı

Faz 1–3 **ürün** üretir; bu faz **kanıt** üretir. Üç ayrı sebeple:

| Neden | Hangi maddeler |
|-------|----------------|
| **Rapor zorunluluğu** — yazılmazsa rapor eksik kalır | **#38** (model başarısı) |
| **Verilmiş kararın gereği** — karar verilmiş ama uygulanmamış | **#42** (outbox yerine tarama, `DURUM.md` §2.1) |
| **Var olanı görünür kılmak** — iş zaten yapılmış, kimse görmüyor | **#39** (94 test), **#40** (cache/worker kazancı), **#41** (kuyruk derinliği), **#43** (51 uç) |

**Zamanlama uyarısı — üç madde Faz 0 ile birlikte yapılırsa iki iş tek seferde biter:**

- **#43** (birleşik OpenAPI) ↔ **#F5** (README + doküman)
- **#41** (kuyruk derinliği metriği) ↔ **#F6** (HPA'nın ölçeklenme sinyali bu metrik)
- **#39** (CI) ↔ **#F6**'daki doğrulanmamış risk: **NLP ve YOLO imajları hiç derlenmedi**;
  CI bunu her push'ta otomatik yakalar.

---

## Fazın maddeleri

| Sıra | # | Madde | Eski ad | Maliyet | Durum | Bağlantı |
|------|---|-------|---------|---------|-------|----------|
| 1 | **#38** | BERT modelinin ölçümü | C5 | 🟢⭐ | ⬜ | **rapor için zorunlu** |
| 2 | **#42** | Mutabakat taraması | D5 | 🟢 (1 saat) | ⏸ | `DURUM.md` §2.1 kararı |
| 3 | **#39** | CI/CD — GitHub Actions | D1 | 🟢⭐ | ⏸ | #F6 riskini kapatır |
| 4 | **#43** | Birleşik OpenAPI (gateway) | D7 | 🟢 | ⏸ | #F5 ile birlikte |
| 5 | **#40** | Yük testi | D2 | 🟢⭐ | ⏸ | `DURUM.md` §2.2 |
| 6 | **#41** | Prometheus + Grafana | D3 | 🟡 | ✅ | #F6 HPA sinyali |
| 7 | **#44** | Idempotency-Key (yazma yolu) | D8 | 🟢 | ⏸ | — |
| 8 | **#45** | Yedekleme / geri yükleme | D9 | 🟢 | ⏸ | — |

```
#38  (tek başına, rapor bloklayıcı — en erken alınacak madde)
#F5 ──→ #43        #F6 ──→ #41 ──→ HPA        #39 ──→ NLP/YOLO imaj riski kapanır
```

**Sadece ikisi yapılabilecekse:** **#38 → #39.** Biri raporun eksik kalmasını engeller, diğeri
var olan 94 testi ve derlenmemiş iki imajı tek hamlede görünür kılar.

---

## #38 — BERT modelinin ölçümü 🟢⭐ ⬜ *(eski C5)*

Kod değil **rapor** işi ama etkisi büyük. Şu an modelin ne kadar iyi olduğuna dair **tek bir sayı
yok**. Test kümesinde **etiket bazında precision / recall / F1** + karışıklık matrisi çıkar.
Jüri "modelin başarısı ne?" diye **kesin soracak** — "0.5 eşik kullandım" cevabı yeterli değil.
Eşiği (0.5) **F1'e göre optimize etmek** ayrı bir katkı olur.

**Devir:** `yapay-zeka` ajanı + `model-olcum` skill'i. *Bu skill sayı üretmeden bitmez.*

**Bitti sayılma ölçütü.** 8 etiketin her biri için precision/recall/F1 tablosu + karışıklık matrisi
var; eşiğin 0.5'te kalması ya da değişmesi **ölçüme dayandırılmış**; sayılar rapora ve
`ozetler/faz4-ozet.html`'e girdi.

---

## #42 — Mutabakat taraması 🟢 ✅ *(eski D5)*

`DURUM.md` §2.1'de **kararı verilmiş ama yazılmamış**: `classified = false` kalmış ve 10 dakikadan
eski yorumları bulup event'lerini yeniden bırakan script. Outbox'a alternatif olarak seçilen çözüm —
**seçtiğin çözümü yazmamış olmak** zayıf nokta. Yarım gün değil, bir saat.

```sql
SELECT id, text FROM menu_comments
WHERE classified = false AND created_at < now() - interval '10 minutes';
```

⚠️ **Cronjob'a dönmez:** olay yolu hâlâ event-driven; bu yalnızca bir güvenlik ağı. Yazma idempotent
(`classified = false` koşulu) olduğu için çift saymaz.

**Bitti sayılma ölçütü.** Elle `classified=false` bırakılmış bir yorum, tarama çalıştıktan sonra
sınıflandırılmış oluyor; tarama iki kez çalıştığında etiket sayaçları bozulmuyor.

---

## #39 — CI/CD (GitHub Actions) 🟢⭐ ✅ *(eski D1)*

Push'ta `pytest` çalışsın, yeşilse imajlar derlensin. **94 testin var ama kimse çalıştığını
görmüyor** — README'ye yeşil rozet o testleri görünür kılar. Ayrıca F1'in doğrulanmamış kısmını
(**NLP/YOLO imajları hiç derlenmedi**) CI otomatik kapatır: derlenmiyorsa her push'ta kırmızı yanar.

**Devir:** `dagitim-devops` + `k8s-dagitim`.

**Bitti sayılma ölçütü.** Bir push'ta testler koşuyor, 10 imajın tamamı (7 servis + 3 worker)
derleniyor; README'de yeşil rozet var; bilerek kırılan bir test CI'ı kırmızıya çeviriyor.

---

## #43 — Birleşik OpenAPI 🟢 ✅ *(eski D7)*

Her servisin `/docs`'u ayrı. Gateway'in bunları toplayıp tek Swagger sunması hem teslim dokümanı
olur hem mobil tarafın işini kolaylaştırır. **#F5 ile birlikte yapılırsa iki iş tek seferde biter.**

**Bitti sayılma ölçütü.** Gateway üzerinden tek adreste 8 servisin uçları görünüyor; internal uçlar
bu dokümanda **görünmüyor** (gateway zaten 404 veriyor, doküman da sızdırmamalı).

---

## #40 — Yük testi 🟢⭐ ✅ *(eski D2)*

k6 ya da Locust: "200 eşzamanlı kullanıcı, `/businesses/curated`, p95 = ? ms". Sonra **cache'i
kapatıp aynı testi tekrarla** → Redis'in ne kazandırdığını sayıyla göster. Aynısını worker'lar için
de yap: 1000 event bırak, kuyruk ne kadar sürede boşalıyor, replika iki katına çıkınca ne oluyor.

**Devir:** `yuk-testi` skill'i. `DURUM.md` §2.2'deki C2 ölçümünde beklentin yanlış çıkmıştı —
tam da bu yüzden değerli.

**Bitti sayılma ölçütü.** En az bir okuma ucu için p50/p95/p99 + hata oranı tablosu; aynı ucun
**cache açık / kapalı** karşılaştırması; 1000 event'lik kuyruk boşalma süresi 1 ve 2 replikayla
ölçülmüş.

---

## #41 — Prometheus + Grafana 🟡 ✅ *(eski D3)*

`prometheus-fastapi-instrumentator` ile uçlar bir satırda enstrümante edilir. Asıl değerli metrik
**kuyruk derinliği** (`XLEN stream:*`) — hem Grafana panosu olur hem **#F6**'daki HPA'nın
ölçeklenme sinyali. Canlı bir pano demoda çok iyi durur.

**Devir:** `dagitim-devops` + `k8s-dagitim`.

**Bitti sayılma ölçütü.** Grafana'da istek gecikmesi + kuyruk derinliği paneli var; #F6'daki HPA
bu metriği okuyor; 1000 event bırakıldığında panoda tepe ve düşüş görülüyor.

**Sonuç (2026-09-17).** Uçtan uca doğrulandı, `docker compose --profile monitoring up -d`
ile açılır (varsayılan çekirdekte değil — `ai`/`chatbot` ile aynı desen, RAM baskısı).

*Enstrümantasyon.* 8 FastAPI servisinin (auth/business/menu/user/media/chatbot/nlp/
food-classification) `main.py`'sine tek satır: `Instrumentator().instrument(app).expose(app,
include_in_schema=False)`. Bağımlılık kök `requirements.txt`'e eklendi (8 servisin hepsi zaten
onu okuyor, tek yer). `/metrics` gateway'den **dışarı açılmaz** — health/ready gibi bilinçli
olarak internal kaldı; Prometheus servislere doğrudan compose ağından (`auth:8000/metrics` vb.)
bağlanıyor. Tüm 8 imaj (NLP ve YOLO **dahil** — daha önce hiç derlenmemişlerdi) yeniden
derlendi ve `docker compose ps` ile `healthy` görüldü; Prometheus `/api/v1/targets`'ta 8'i de
`up` gösterdi.

*Kuyruk derinliği exporter'ı — canlı testte gerçek bir tasarım hatası yakalandı.* Yeni küçük bir
servis: `monitoring/queue_exporter` (ayrı `requirements.txt`, `shared/event_bus.py`'ye ihtiyacı
var diğer taraftan hiçbir ağır bağımlılığı yok). Stream listesi `STREAM_*` sabitlerinden
**otomatik** çıkarılıyor (yeni stream = exporter koduna dokunmadan panoya düşer). İlk tasarım
tek metrik olarak ham `XLEN` veriyordu — görev tanımındaki ilk öneri de buydu. Canlı denemede
`stream:star` zaten ~1000 kayıt taşıyordu ve `lag=0` (hepsi işlenmişti); 1000 yeni event
bırakılıp işlendikten sonra `XLEN` **2007**'ye çıkıp orada SABİT KALDI — çünkü Redis Streams'te
ACK'lenen kayıt kendiliğinden silinmez, yalnızca `MAXLEN ~10000` aşılınca budanır. Yani ham
XLEN "tepe+düşüş" ölçütünü **karşılayamıyordu** — tam olarak #40(c)'de zaten yazılı olan
"yalnız `XPENDING`'e bakmak yanlış" bulgusunun bir başka görünümü. Çözüm: exporter artık İKİ
metrik veriyor —

- `lk_queue_backlog{stream=...}` = tüketici grubunun `lag+pending` toplamı (panonun **asıl**
  metriği, `scripts/load/kuyruk.py`'deki `bekleyen()` ile aynı mantık),
- `lk_queue_depth{stream=...}` = ham `XLEN` (ikincil/teşhis paneli — "MAXLEN budamasına ne
  kadar yaklaştık").

Stream→tüketici grubu haritası (`cg-rating`, `cg-mail`, `cg-nlp`, `cg-push`, `cg-account`) her
worker'ın kendi `worker.py`'sindeki `GROUP` sabitiyle elle senkron tutuluyor (worker paketlerini
import etmek config/bağımlılık ağacını sürüklerdi).

*Canlı doğrulama (kanıt, tahmin değil).* `stream:star`'a 1000 gerçek `business_id`'li event
bırakıldı (`redis-cli`/pipe ile). Prometheus'tan 4 saniyelik aralıklarla sorgulanan
`sum(lk_queue_backlog{stream="stream:star"})`:

| t | backlog |
|---|--------:|
| +0 sn | **1000** |
| +4 sn | **522** |
| +8 sn | **0** |

Aynı pencerede `lk_queue_depth{stream="stream:star"}` **1007 → 2007**'ye çıkıp orada kaldı —
iki metriğin neden ayrı tutulduğunun sayısal kanıtı. Bu, faz4.md'nin bitti ölçütündeki "tepe ve
düşüş" beklentisini karşılıyor.

*Grafana.* Datasource (Prometheus) ve dashboard (`monitoring/grafana/dashboards/
lezzet-kapisi.json`: p95 gecikme + backlog + ham XLEN + req/sn + exporter durumu, 5 panel)
**provizyon dosyalarından otomatik** yükleniyor — "tek komutla ayağa kalksın" ilkesi, elle "Add
data source" tıklama YOK. `curl localhost:3000/api/search` ile dashboard'un ve
`localhost:3000/api/datasources` ile datasource'un gerçekten yüklendiği doğrulandı.

*Gateway (#54'e hazırlık).* `/admin/grafana/` reverse-proxy eklendi (`gateway/nginx.conf`,
chatbot/food-classification'daki "değişkenli proxy_pass, resolver istek anında çözer" deseniyle
aynı — `monitoring` profili kapalıyken yalnız bu yol 502 döner). Grafana
`GF_SERVER_SERVE_FROM_SUB_PATH` ile aynı path'ten servis veriyor. **Bilinçli sınır:** nginx bir
JWT katmanı değil (dosyanın kendi notu); Grafana `GF_AUTH_ANONYMOUS` ile salt-okunur açık.
Gerçek "yalnız admin görsün" kısıtı #54'te mobilin JWT kontrolünden SONRA bu ekrana
yönlendirmesiyle sağlanacak — bitirme kapsamında yeterli, üretimde Grafana OAuth/SSO gerekirdi.
`curl localhost:8080/admin/grafana/login` → 200 ile doğrulandı; `curl localhost:8080/metrics` ve
`/health` hâlâ 404 (tek kapı ilkesi bozulmadı).

**Kalan:** #F6'daki HPA'nın `lk_queue_backlog`'u gerçekten okuması (K8s manifestleri henüz
yazılmadı — bu, `k8s-dagitim` skill'inin F2/F3 sonrası adımı).

**Ek bulgu (2026-09-17, Faz 6 canlı test sırasında) — NLP servisi bu enstrümantasyon eklendiğinden
beri kırıktı, kimse fark etmedi.** `nlp-worker` `ai` profilinde olduğu için normal `docker compose
up -d` onu hiç başlatmıyor — bu yüzden `/nlp-api/internal/classify`'a hiçbir gerçek istek
gitmiyordu ve pytest'teki chatbot/nlp testleri ASGITransport ile mock'landığı için gerçek konteyner
imajını hiç çalıştırmıyordu. Faz 6'da 30 gerçek yorum eklenip `nlp-worker` ilk kez elle açılınca
HER istek 500 döndü: `services/nlp/requirements.txt`'te `fastapi>=0.115` (üst sınırsız) diğer 7
servisin hepsinin sabitlediği `fastapi==0.115.5`'ten farklı olarak en son `fastapi==0.141.1` +
`starlette==0.52.1`'i çekmiş; bu ikili `prometheus-fastapi-instrumentator==7.1.0` ile uyumsuz
(`route.path` → `AttributeError: '_IncludedRouter' object has no attribute 'path'`, yalnız
`app.include_router()` ile bağlanan uçlarda — `/health`/`/ready` `@app.get` ile doğrudan tanımlı
olduğu için healthcheck hep yeşil kalmış, sorunu gizlemiş). **Düzeltme:** `fastapi>=0.115` →
`fastapi==0.115.5` (diğer servislerle aynı), imaj yeniden derlendi, 25 yorum DLQ'ya düşmüştü
(`stream:comment:dlq`) — kök neden giderildikten sonra tek seferlik bir betikle `stream:comment`'e
geri yayınlandı (`scripts/dlq.py`'nin kendi notu "DLQ okunur, düzeltilince kaynağından yeniden
tetiklenir" ilkesine uygun). Sonuç: 36/36 yorum gerçek BERT etiketleriyle sınıflandı, doğrulandı.
**Ders:** pinsiz bir üst sınır (`>=`) tek bir serviste unutulursa, o servisin imajı her yeniden
derlendiğinde farklı (ve giderek daha uyumsuz) bir sürüm çekebilir — healthcheck'in kapsamadığı
gerçek uçlar sessizce kırılabilir. `nlp/requirements.txt`'in kendi notu ("torch/numpy pinlenmez,
transformers sabitlenir çünkü API'si sürümle değişir") fastapi için de geçerliydi, atlanmıştı.

---

## #44 — Idempotency-Key 🟢 ✅ *(eski D8)*

Mobil aynı yorumu iki kez göndermesin (kötü ağ + kullanıcının iki kez basması). İstemci bir anahtar
üretir, sunucu Redis'te tutar, tekrar gelirse ilk yanıtı döner. "Idempotent recompute" fikri projede
zaten var; bunu **yazma yoluna** da taşımak tutarlı olur.

**Bitti sayılma ölçütü.** Aynı `Idempotency-Key` ile iki kez gönderilen yorum tek satır yaratıyor ve
ikinci istek **ilk yanıtı** dönüyor (test ile doğrulanmış).

---

## #45 — Yedekleme / geri yükleme 🟢 ✅ *(eski D9)*

`pg_dump` + geri yükleme adımı. Yazmak yarım saat ama *"veri kaybında ne yapıyorsun?"* sorusuna
cevabın olur.

**Bitti sayılma ölçütü.** Dört DB'nin yedeği tek komutla alınıyor; boş bir ortama geri yüklenip
uygulama ayağa kalkıyor — **geri yükleme denenmiş** olmalı, yedek almak tek başına sayılmaz.

---

## Faz bitişi

Maddeler ✅ olduğunda `hafiza-senkron` skill'i ile:

1. `RAKIP_ANALIZI.md` §2 panosunda Faz 4 satırları ✅ yapılır.
2. Ölçülen sayılar `DURUM.md` §1'deki snapshot'a işlenir (test sayısı, p95, BERT F1) —
   **"94 test yeşil" gibi sayılar tek yerde tutulur, dağıtılmaz.**
3. `README.md`'ye CI rozeti ve ölçüm özeti eklenir.
4. **`ozetler/faz4-ozet.html` üretilir** — içerik şartnamesi: `RAKIP_ANALIZI.md` §6.
   Faz 4 için özellikle: etiket bazında F1 tablosu + karışıklık matrisi · p95 grafiği
   (cache açık/kapalı) · kuyruk boşalma eğrisi (1 vs 2 replika) · CI akış şeması ·
   *"outbox yerine mutabakat taraması"* kararının ölçülmüş gerekçesi.

> Bu faz bittiğinde sunumda söylenecek cümle şu olmalı: *"Kararlarımı anlatmıyorum, ölçtüm."*

---

## Bu turda ne yapıldı (2026-09-17) — Faz 4: 7/8

**#41 Prometheus + Grafana** ✅ — ayrıntılar yukarıda kendi bölümünde ("Sonuç (2026-09-17)").
Kısaca: 8 servise tek satır enstrümantasyon · `monitoring/queue_exporter` (canlı testte ham
`XLEN`'in "tepe+düşüş" ölçütünü karşılamadığı bulundu, `lag+pending` backlog metriğine
geçildi) · Grafana dashboard'u provizyon dosyalarından otomatik yükleniyor · gateway'e
`/admin/grafana/` (Faz 5 #54'ün ön koşulu artık karşılandı). Geriye yalnız **#38** (BERT
ölçümü) kaldı.

## Bu turda ne yapıldı (2026-08-22) — Faz 4: 6/8

**#42 Mutabakat · #44 Idempotency · #43 OpenAPI · #39 CI · #40 Yük testi · #45 Yedekleme** ✅
**#38 BERT ölçümü · #41 Prometheus+Grafana** — kullanıcı bilerek erteledi.

### #42 — Mutabakat taraması

`DURUM.md` §2.1'de "outbox gerekmiyor, yerine mutabakat" denmişti; **seçtiğin çözümü
yazmamış olmak** zayıf noktaydı, artık `scripts/mutabakat.py` var. Cronjob DEĞİL: elle ya
da CI'da çalışan bir güvenlik ağı, ve yalnız **yarım kalmışları** okuyor (kısmi indeks),
v1'in "her şeyi tara" cronjob'una dönmüyor.

### #44 — Idempotency-Key

Kötü ağda kullanıcı düğmeye iki kez basınca iki yorum yazılıyordu. Anahtarı **istemci**
üretir (sunucu üretseydi "aynı istek" diye bir kavram olmazdı). Anahtar `sub` ile birlikte
saklanıyor: iki kullanıcı aynı UUID'yi üretse bile birbirinin yanıtını göremez.

### #40 — Yük testi ÜÇ GERÇEK HATA ortaya çıkardı

Ölçümün asıl getirisi bunlar; hiçbiri fonksiyonel testlerle görünmüyordu (`docs/olcumler.md`).

**(a) Cache Redis düşünce tüm site kilitleniyordu.** `redis.from_url` timeout'suzdu:
`/geo/cities` p95 **30.086 ms**, %100 hata. Modülün "best-effort, hata yutulur" sözü kâğıt
üzerinde doğruydu ama işlemiyordu — *hata gelmiyordu ki yutulsun.* Timeout + **devre
kesici** ile p50 30.061 ms → **69 ms**, 0 hata. Bir CACHE kesintisinin TAM kesintiye
dönüşmesi, `shared/ratelimit.py`'nin fail-open gerekçesinde uyardığı şeyin ta kendisiydi.

**(b) Worker'lar hiç ölçeklenemiyordu.** `container_name` sabitti; Docker sabit adlı
servisten ikinci kopya açamıyor. İlk "replika ×2" ölçümü **sessizce tek worker'la** koştu
ve `0.96x` verdi — ölçüm değil kurulum yanlıştı. Kaldırıldıktan sonra gerçek **2.5x**
(iki bağımsız koşum: 2.50x, 2.51x). **#41 (HPA) bu düzeltme olmadan çalışmazdı.**

**(c) Ölçümün kendisi yanlıştı.** Kuyruk yalnız `XPENDING` ile izleniyordu; `pending` =
"okundu ama ACK'lenmedi", XADD'den hemen sonra 0 döner ve ölçüm "boşaldı" sanıp anında
biterdi (1000 event 2.2 sn'de "işlendi" göründü). Doğrusu **`lag + pending`**.

### #40 — Cache hipotezi ÇÜRÜDÜ (dürüstçe yazıldı)

> Hipotez: "Cache açıkken p95 en az 3 kat düşüktür."

| Uç | p95 açık | p95 kapalı | Kazanç |
|---|---:|---:|---:|
| curated | 277 ms | 297 ms | %7 |
| nearby | 296 ms | 282 ms | **−%5** |
| cities | 235 ms | 208 ms | **−%11** |

Sebep tasarımdan çıkıyor: `*_stats` sayaçları **bilerek** cache'lenmiyor, yani cache açıkken
de DB'ye gidiliyor — bir sorgu kalkıyor, bir Redis turu ekleniyor. Doğru cümle: *"Cache
okuma yolunu DB'den yalıtıyor; bu ölçekte gecikme kazancı yok, dayanıklılık kazancı var."*
"Redis koyduk, hızlandı" demek bu ölçümden sonra dürüst olmaz.

**Worker hipotezi DOĞRULANDI:** 1 replika 99-110 event/sn, 2 replika 247-275 (2.5x).
**Stream izolasyonu sayısal kanıtla**: 1000 event `stream:star`'a bırakıldı, `stream:mail`
ve `stream:comment` uzunlukları hiç değişmedi.

### #45 — Yedekleme: GERİ YÜKLEME DENENDİ

Ölçüt "yedek almak tek başına sayılmaz" diyordu. `--dogrula` döngüyü kapatıyor: yedek al →
boş DB'ye geri yükle → **satır sayılarını karşılaştır**. Sonuç: **15 tablonun satır
sayıları aynı.**

İlk deneme yanlış alarm verdi (`cities` kaynakta 0, kopyada 81): `pg_stat_user_tables.n_live_tup`
**tahmini** bir değer, `ANALYZE` çalışmadan güncellenmiyor. Gerçek `count(*)`'a geçildi.

### #39 — CI

İki iş bilerek ayrı: `test` (dakikalar, her push) ve `images` (torch indiriyor, yalnız
master'a push'ta). Bir PR'ın "testler geçiyor mu" cevabını 20 dakika bekletmek, CI'ın işe
yaramaz hâle gelmesinin en hızlı yolu.

### #43 — Birleşik OpenAPI

Şema **statik** üretiliyor, gateway sunuyor: nginx bir Python uygulaması değil, çalışma
zamanında şema toplaması için araya yeni bir servis koymak gerekirdi. Internal uçlar ve
K8s probe'ları (`/health`, `/ready`) dokümandan **eleniyor** — gateway onları zaten
404'lüyor, doküman da sızdırmamalı.

## #38 sonuç — BERT ölçümü (2026-10-09) ✅

Test kümesi: `tests/olcum/bert_test_kumesi.jsonl` — **102 örnek**, eğitim verisinden bağımsız, elle
yazılıp elle etiketlenmiş (eğitim verisi depoda yok; sonuç "alan genellemesi" diye okunmalı).
Betik: `scripts/bert_olcum.py` (nlp konteynerinde çalışır; çıktı `tests/olcum/bert_olcum.json`).

| Etiket | P (0.5) | R (0.5) | F1 (0.5) | F1 (etiket başına en iyi eşik, iyimser) | Destek |
|---|---|---|---|---|---|
| hijyen | 0.78 | 0.47 | 0.58 | 0.79 | 15 |
| kurye | 1.00 | 0.75 | 0.86 | 0.97 | 16 |
| kotu_lezzet | 0.92 | 0.69 | 0.79 | 0.81 | 16 |
| porsiyon | 1.00 | 0.71 | 0.83 | 0.96 | 14 |
| eksik_urun | 0.92 | 0.73 | 0.81 | 0.91 | 15 |
| fiyat_problemi | 1.00 | 0.50 | 0.67 | 0.86 | 16 |
| genel_olumlu | 0.81 | 0.72 | 0.77 | 0.81 | 18 |
| belirsiz | 0.27 | 0.70 | 0.39 | 0.70 | 10 |

| Ölçü | Eşik 0.5 | **Eşik 0.2 (seçilen)** |
|---|---|---|
| Mikro F1 | 0,702 | 0,812 |
| Makro F1 | 0,712 | 0,811 |
| Precision / Recall (mikro) | 0,752 / 0,658 | 0,815 / 0,808 |
| Çapraz doğrulama (2 kat, mikro F1) | 0,757 · 0,649 | **0,840 · 0,783** |

**Yorum:** 0.5'te model çekingen — precision yüksek, recall düşük; gerçek şikâyetlerin üçte birini
"belirsiz"e atıyordu (`belirsiz` precision 0,27). Zayıf olanlar `hijyen` (R 0,47; "yapış yapış",
"hamamböceği" gibi dolaylı ifadeler) ve `fiyat_problemi` (R 0,50). `kotu_lezzet` ↔ `hijyen` karışıyor
("et kokuyordu" → hijyen).

**Karar:** tek eşik **0.2** — iki katın da en kötüsünü en yükseğe taşıyan değer (maks-min ölçütü).
Etiket başına eşik reddedildi: katlar arasında 0,15↔0,70 oynuyordu (100 örnekte ezber). Değişiklik
yalnız yeni yorumları etkiler; eski sayaçlar yeniden sınıflandırılmadı.

## #55 sonuç — OpenTelemetry + Jaeger (2026-10-09) ✅

`shared/izleme.py` — 7 servisin `main.py`'si `izleme.kur(app, ad)` çağırır. `OTEL_EXPORTER_OTLP_ENDPOINT`
boşsa no-op (varsayılan). Açmak: `.env`'e `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318`,
`docker compose --profile tracing up -d jaeger` (+ servisleri yeniden başlat), arayüz
http://localhost:16686. httpx enstrümantasyonu `traceparent`'ı iç uç çağrılarına taşır.

**Kanıt:** host'ta business + chatbot iz açıkken `/chatbot/acilis` → Jaeger'da tek iz, 11 span,
servisler `lezzet-chatbot` + `lezzet-business` (zincir doğru yayılıyor).
**Kapsam dışı (bilinçli):** Redis Streams → worker geçişi izlenmez (event sözleşmelerine
`traceparent` eklemek gerekirdi); sağlık/metrik uçları izden hariç.
**Not:** imajlar henüz yeniden derlenmedi (disk dar); paketler kök `requirements.txt`'te, bir
sonraki derlemede girer. Kod paketsiz de açılır (no-op).

