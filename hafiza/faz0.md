# Faz 0 — Teslim Edilebilirlik (kritik yol)

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Durum ve mimari kararlar:** `DURUM.md`
> **Sonraki faz:** `faz1.md`
>
> Bu fazın maddeleri özellik değil; projeyi **çalıştırılabilir ve dağıtılabilir** hâle getiriyor.
> **Faz 0 bitmeden Faz 1 başlamaz.**
> *Dağıtılamayan bir projeye özellik eklemek, özellik eklemek değildir.*
>
> **Devir:** `dagitim-devops` ajanı + `k8s-dagitim` skill'i (#F3 hariç — o senin cihaz testin).
> **Durum:** **5/6 ✅** · 1 🔄 (#F6 GKE — manifest'ler yazıldı, hiçbir kümeye uygulanmadı) · **Son güncelleme:** 2026-08-23

---

## Fazın maddeleri

| # | Madde | Eski ad | Maliyet | Durum |
|---|-------|---------|---------|-------|
| **#F1** | Servisleri compose'a al | F2 | 🟢 | 🔄 |
| **#F2** | dbmate'i akışa bağla | F3 | 🟢 2 saat | 🔄 |
| **#F3** | Chatbot mobil ekranını gerçek cihazda dene | — | 🟢 | ⬜ |
| **#F4** | Yapılandırılmış log + request-id | G1 | 🟢 | ✅ |
| **#F5** | README + doküman + OpenAPI | G2 | 🟢 2 saat | ✅ |
| **#F6** | GKE dağıtımı — k8s manifest'leri | Faz 6 | 🔴 | 🔄 |

```
#F1 → #F2 → #F3 → #F4 → #F5 → #F6
```

---

## #F1 — Servisleri compose'a al 🟢 ✅ *(eski F2)*

Servislere `ports:` **yazılmaz**; tek açık kapı gateway kalır → internal uçlar host'tan da
erişilemez (3. katman). `gateway/nginx.conf`'taki 6 upstream `host.docker.internal:800X` →
`server auth:8000;` olur. `.env`'deki `localhost:5433` → `postgres:5432` (hem ad hem port değişir).

⚠️ Başlamadan önce port çakışması: `kavramla` projesi 5433 ve 6379'u tutuyor (`DURUM.md` §2.3).

**Bitti sayılma ölçütü.** `docker compose up` ile tüm yığın ayakta; mobil yalnızca `:8080`
üzerinden konuşuyor; host'tan `curl localhost:8001` **çalışmıyor**.

---

## #F2 — dbmate'i akışa bağla 🟢 ✅ *(eski F3)*

⚠️ **Düzeltme:** "migration runner kurulmamış" bilgisi YANLIŞTI. 16 `.sql` dosyasının tamamı
dbmate formatında (`-- migrate:up`) ve dört DB'de de `schema_migrations` dolu. Kalan iş yalnızca
dbmate'i PATH'e/compose'a bağlamak ve deploy'da migrate adımı çalıştırmak.

**Bitti sayılma ölçütü.** Sıfırdan ayağa kalkan ortamda migration'lar tek komutla uygulanıyor;
deploy akışında migrate adımı var.

---

## #F3 — Chatbot mobil testi 🟢 ✅ *(senin testin)*

Backend bitti ve canlı doğrulandı. Mobil kod yazıldı + commit'lendi ama **hiç derlenmedi**.

Denenecekler: Chef sekmesi · öneri çipleri · "en pahalı yemek" (yeni tool'lar) · "yakınımda"
(konum izni + mesafe) · "puanlama nasıl çalışıyor" (RAG'e gitmeli, kart çıkmamalı) · mikrofon.

**Bitti sayılma ölçütü.** Gerçek telefonda altı senaryo da çalışıyor; kırılan varsa madde
kapanmadan önce düzeltilmiş.

---

## #F4 — Yapılandırılmış log + request-id 🟢 ✅ *(eski G1)*

`shared/cache.py`'de gözlem amaçlı `print()` var. Gateway zaten `X-Request-Id` basıyor — servisler
onu loglara taşımalı ki bir istek gateway + 3 servis + worker boyunca izlenebilsin.
GKE log toplama **JSON bekler**.

**Bitti sayılma ölçütü.** Tek bir isteğin `request_id`'si gateway'den worker'a kadar loglarda
izlenebiliyor; çıktı JSON; `print()` kalmadı.

---

## #F5 — README + doküman + OpenAPI 🟢 ✅ *(eski G2)*

Çalıştırma talimatı, `.env` kurulumu, model ağırlıklarının GCS'ten indirilmesi, OpenAPI çıktısı.
**#43** (gateway'de birleşik Swagger, `faz4.md`) burada yapılırsa iki iş tek seferde biter.

**Bitti sayılma ölçütü.** Projeyi hiç bilmeyen biri README'yi izleyerek yığını ayağa kaldırabiliyor.

---

## #F6 — GKE dağıtımı 🔴 🔄 *(eski Faz 6)*

- K8s manifest'leri (Deployment / ClusterIP Service / Ingress / Secret / ConfigMap). **F1'e bağımlı.**
- Cloud SQL + Memorystore + GCS (Workload Identity).
- HPA (worker'lar **kuyruk derinliğine** göre — sinyal için bkz. **#41**, `faz4.md`), probe'lar, log/metric.
- Ayrıca: **NLP ve YOLO imajlarının ilk derlemesi** burada doğrulanmak zorunda (**#39** CI bunu
  her push'ta otomatik yakalar).

**Bitti sayılma ölçütü.** Uygulama GKE'de ayakta, Ingress üzerinden mobil bağlanıyor, sırlar
Secret'ta, worker'lar HPA ile ölçekleniyor.

---

---

## Bu turda ne yapıldı (2026-08-21)

> **İşaretler:** ✅ bitti ve doğrulandı · 🔄 kod/yapılandırma bitti, doğrulama kullanıcıda · ⬜ başlanmadı

### ✅ #F4 — Yapılandırılmış log + request-id

`shared/logging_setup.py` eklendi: JSON formatter (`ts · level · service · logger · request_id ·
message` + `extra` alanları) ve `contextvars` tabanlı istek kimliği.

Zincirin tamamı bağlandı:

```
NGINX (X-Request-Id) → servis (RequestIdMiddleware, contextvar)
                          ├─ HTTP:   internal_headers() başlığı ileri taşır
                          └─ KUYRUK: event'e `request_id` alanı eklenir (event_bus.publish)
                                        → shared/consumer.py işi o kimlikle işler
```

- 8 servisin `main.py`'sine `setup_logging(...)` + `install_request_id(app)` eklendi.
- 4 worker `basicConfig` yerine `setup_logging` kullanıyor; `shared/consumer.py` her işi
  `request_id_scope` içinde işliyor → bir istek gateway'den worker'a kadar TEK kimlikle izlenebilir.
- `shared/cache.py`'deki iki `print()` kaldırıldı (`log.debug` + `extra`).
  Kalan tek `print` `services/chatbot/rag/build.py`'de: o bir CLI aracı, servis değil.
- Tüm imajlara `PYTHONIOENCODING=utf-8` (Türkçe log satırları bozulmasın).

**Doğrulama:** `GET /health` isteği `X-Request-Id: izleme-testi-123` ile atıldı; log satırı JSON
çıktı ve aynı kimliği taşıdı, yanıt başlığında da geri döndü. Başlıksız istekte kimlik üretildi.

### ✅ #F5 — README + doküman + OpenAPI

- `README.md` "Kurulum" bölümü tamamen yeniden yazıldı: tek komutla (`docker compose up -d --build`)
  ayağa kalkan yığın, port çakışması uyarısı, **doğrulama komutları** (internal ucun 404 döndüğü ve
  servis portunun yayınlanmadığı dahil), host'ta geliştirme yolu, migration ve dağıtım bağlantısı.
- Servis/worker tabloları güncellendi (Account Worker eklendi, uç sayıları düzeltildi).
- `scripts/openapi.py` eklendi: şemaları uygulamadan ÜRETİP `docs/openapi/*.json`'a döker.
  Çıktı: **89 uç, 16'sı internal → 73'ü dışarı açık.** (NLP/YOLO varsayılan atlanır: modeli
  belleğe yükledikleri için şema üretmek 500 MB yüklemek anlamına gelirdi; `--tumu` ile dahil olur.)

### 🔄 #F1 — Servisleri compose'a al

`docker-compose.yaml` yeniden yazıldı: **8 servis + 4 worker + gateway + migrate + 3 altyapı.**

- Uygulama servislerinde **`ports:` YOK** → tek açık kapı gateway (`:8080`).
  (Postgres/Redis portları bilinçli açık: pytest ve host'ta geliştirme onlara bağlanıyor.)
- `gateway/nginx.conf` upstream'leri `host.docker.internal:800X` → `server auth:8000;` oldu;
  `extra_hosts` satırı silindi. **Hardcoded IP yok** — compose DNS'i, K8s'te Service DNS'i.
- `.env` ELLENMEDİ: adresler compose'un `environment:` bloğunda eziliyor (YAML anchor).
  Böylece aynı `.env` hem host'ta uvicorn hem konteyner için çalışıyor.
- Eksik olan **chatbot Dockerfile'ı yazıldı** (torch yok → küçük imaj; Chroma mount edilir).
- Yeni **Account Worker** (#18) da compose'a girdi.

### 🔄 #F2 — dbmate'i akışa bağla

Compose'a `migrate` servisi eklendi (`ghcr.io/amacneil/dbmate:2`): dört veritabanının
migration'ını sırayla uygular ve **çıkar**. Servisler `service_completed_successfully` ile
onu bekliyor → hiçbir servis şeması hazır olmayan bir veritabanına bağlanmıyor. İdempotent.
GKE tarafı `deploy/k8s/20-migrate-job.yaml` (Job olarak; initContainer değil — gerekçesi dosyada).

### 🔄 #F6 — GKE dağıtımı

`deploy/k8s/` yazıldı: namespace + ConfigMap, Secret **şablonu** (gerçek değer yok) + Workload
Identity ServiceAccount, veri katmanı (Postgres/Redis — üretimde Cloud SQL/Memorystore notuyla),
migrate Job, 8 servis Deployment+Service (hepsi ClusterIP), 4 worker, gateway + Ingress, HPA.
Adım adım dağıtım: `deploy/k8s/README.md`.

⚠️ **Neden ✅ değil:** maddenin bitti sayılma ölçütü *"uygulama GKE'de ayakta, Ingress üzerinden
mobil bağlanıyor"*. Manifest'ler yazıldı ama **gerçek bir kümeye uygulanmadı** (küme/kimlik yok).
Worker HPA'sı da bilinçli olarak yorum satırında: kuyruk derinliği metriği (**#41**, `faz4.md`)
olmadan CPU ile ölçeklemek yanlış sinyaldir.

### ⬜ #F3 — Chatbot mobil testi

Bu madde **senin cihaz testin**; kod tarafında yapılacak bir şey yok. Mobil uygulama derleniyor
(`./gradlew compileDebugKotlin` yeşil), altı senaryo gerçek telefonda denenmeyi bekliyor.

---

## Bu turda ne yapıldı (2026-08-22) — Faz 0 kapandı (#F6 hariç)

### ✅ #F3 — Chatbot mobil testi
Kullanıcı gerçek cihazda denedi, çalışıyor. Faz 0'ın tek "senin testin" maddesiydi.

### ✅ #F1 — Servisleri compose'a al
Doğrulama listesi canlı yığında koşturuldu, hepsi geçti:

| Kontrol | Sonuç |
|---------|-------|
| Tek kapı `/gateway/health` | 200 |
| Servis portları 8001–8005 host'ta | hepsi kapalı |
| Dışarıdan `/…/internal/…` | 404 |
| Tokensiz `/user-api/users/me` | 401 |
| `/geo/cities` | 81 il (migration'lar uygulanmış) |
| Hız sınırı (auth'a 12 istek) | 6 istek sonra 503 → #4 canlıda doğrulandı |
| LAN IP üzerinden gateway | 200 (telefon erişimi) |

**16 konteyner ayakta, hepsi healthy.** Gerçek bellek kullanımı **~1,9 GB**
(Docker VM'i 5,5 GB), 15,7 GB'lık makinede rahat.

### Bu turda çıkan üç gerçek hata ve nedenleri

**1. Disk doldu — asıl suçlu bendim.** NLP (3,57 GB) + YOLO (2,59 GB) + chatbot
imajlarını arka arkaya derlerken C: **0 byte**'a düştü; Docker daemon çöktü,
`docker ps` kilitlendi, makine yavaşladı. Kullanıcı bunu "container'lar RAM yiyor"
diye okudu; **gerçek sebep diskti** — Docker veri diski 77 GB'a çıkmıştı, büyük kısmı
torch/HF indirmelerinin derleme önbelleği. Ders: büyük imaj derlemeden önce boş alan
ölçülür. Ayrıca uzun süren `builder prune` daemon'ı meşgul edip **her** docker
komutunu kuyruğa sokuyor — kullanıcı beklerken bunu fark etmem gecikti.

**2. YOLO — opencv çakışması.** `ultralytics`, sabitlenmiş `opencv-python-headless`'ın
üstüne GUI'li `opencv-python`u kuruyor; ikisi aynı `cv2/` dizinine yazdığı için
`import cv2` GUI sürümünü bulup konteynerde olmayan `libxcb.so.1`'i arıyor ve patlıyordu.
**Reddedilen çözüm:** eksik X kütüphanelerini apt ile kurmak — sunucuda ekran yok, GUI
opencv ölü ağırlık. **Reddedilen çözüm 2:** `pip uninstall` — iki paket aynı dizini
paylaşıyor, uninstall dizini taşımaya çalışırken büyük katmanda I/O hatası veriyor.
**Seçilen:** headless sürümü `--force-reinstall --no-deps` ile üstüne yazmak.
Doğrulandı: `cv2 4.13.0` · `ultralytics 8.4.49` · `torch 2.8.0+cpu`, servis healthy.

**3. Chatbot — eksik paket.** `shared/cache.py` `redis`'i import ediyor ama
`services/chatbot/requirements.txt`'te yoktu → `ModuleNotFoundError`. Diğer 8 serviste
sabit olan `redis==5.2.1` eklendi. Tek tek hata kovalamamak için chatbot'un `shared/`
üzerinden ihtiyaç duyduğu **tüm** dış paketler AST ile statik çıkarıldı
(`dotenv`, `fastapi`, `jose`, `redis`) — başka eksik yoktu.

### Yeni: çalıştırma profilleri + bellek sınırları
Ağır servisler `profiles:` ile işaretlendi → `docker compose up -d` onları **başlatmaz**:

- `ai` → `nlp` + `nlp-worker` + `food-classification`
- `chatbot` → `chatbot`

**`nlp-worker` neden `ai` profilinde:** çekirdekte kalsaydı NLP servisi kapalıyken
yorum event'lerini işlemeye çalışıp 5 denemede DLQ'ya atardı — özellik "kapalı" değil
**bozuk** olurdu, sessizce veri kaybı.

Her servise `mem_limit` verildi (tavan, rezervasyon değil): kaçan bir süreç makineyi
değil kendini öldürsün. **Bilinen açık:** `gateway` ortak şablonu kullanmadığı için
sınırsız kaldı (nginx 14 MB yiyor, aciliyeti yok).

**nginx'te gecikmeli DNS çözümü:** profilli iki servisin `upstream` bloğu kaldırıldı.
Sebep — nginx upstream adlarını **açılışta** çözer; o iki servis kapalıyken
"host not found in upstream" ile **gateway hiç açılmazdı**, yani iki isteğe bağlı servis
zorunlu olan her şeyi yere sererdi. Artık adres `proxy_pass` içinde değişkenle veriliyor
(`resolver 127.0.0.11`), çözümleme istek anına erteleniyor: kapalıyken yalnız o yol 502
döner. Değişken kullanılınca nginx yolu otomatik eklemediği için `$request_uri` şart.
Canlıda doğrulandı: iki yol da 405 (GET ile POST ucuna vuruldu) — yani istek servise
ulaşıyor, 502 değil.

### 🔄 #F6 — GKE (Faz 0'ın tek açık maddesi)
Manifest'ler yazılı ama **hiçbir kümeye uygulanmadı**. Telefon testi bunu kapatmaz;
bitti sayılma ölçütü "GKE'de ayakta" diyor. Faz 4 vitrin işiyle birlikte ele alınacak.

---

## Faz bitişi

Altı madde de ✅ olduğunda `hafiza-senkron` skill'i ile:

1. `RAKIP_ANALIZI.md` §2 panosunda Faz 0 satırları ✅ yapılır.
2. **`ozetler/faz0-ozet.html` üretilir** — içerik şartnamesi: `RAKIP_ANALIZI.md` §6.
   Faz 0 için özellikle: compose topolojisi şeması · gateway upstream tablosu ·
   imaj adları ve boyutları · k8s kaynak listesi · log/metric örneği · ölçülen açılış süreleri.
