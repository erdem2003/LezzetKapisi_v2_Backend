# Lezzet Kapısı v2 — Durum ve Mimari Kararlar

> "Şu an neredeyiz, hangi karar neden verildi" dosyası.
> Sıradaki işler ve madde ayrıntıları burada değil: `RAKIP_ANALIZI.md` (pano) ve `faz0–4.md`.
>
> **Son güncelleme:** 2026-08-22

---

## 1. Şu an neredeyiz (snapshot)

**Backend:** **8 servis + gateway + 4 worker**, **89 endpoint** (16'sı internal → 73'ü dışa açık),
**135 test yeşil**. Yazılmamış servis kalmadı.
**Mobil:** 84 Kotlin dosyası, Compose + MVVM + Retrofit, Firebase tamamen temizlenmiş.
İkisi de git altında; `./gradlew compileDebugKotlin` yeşil.
**Puan:** mimari tasarım **8/10** · teslim edilebilirlik **7/10**
(git ✅ gateway ✅ compose ✅ k8s manifest ✅ — **gerçek kümede dağıtım hâlâ yok**).

> **Son tur (2026-08-21):** Faz 0 · Faz 1 · Faz 2 birlikte ele alındı.
> Ayrıntı ve madde bazında durum: `faz0.md` · `faz1.md` · `faz2.md` ("Bu turda ne yapıldı").
> Kısaca: 4 yeni tablo (`favorites`, `*_comment_votes`, `*_comment_reports`, `price_history`),
> `businesses`'a 5 yeni sütun, `business_comments`'e 4 yeni sütun, yeni `stream:account_deleted`
> + **Account Worker**, hesap bazlı hız sınırı, yapılandırılmış JSON log + uçtan uca request-id,
> tam compose yığını, `deploy/k8s/` manifest seti, 41 yeni test.

### 1.1 ✅ Tamamlanmış

| Parça | Durum |
|-------|-------|
| **Altyapı** (`docker-compose.yaml`) | PostGIS'li Postgres + iki ayrı Redis (cache=`allkeys-lru`, queue=`noeviction`+AOF) + gateway |
| **`shared/`** | `config`, `jwt_utils`, `auth_dep`, `cache`, `event_bus`, `internal_auth`, `db`, `consumer` |
| **Auth Service** | register / verify / resend / login / refresh / logout + internal credential ucu |
| **User Service** | profil CRUD + `/users/me` gate |
| **Business Service** | CRUD, yıldız, yorum, PostGIS `nearby`, `/geo/cities` + `/geo/districts`, search / curated, cache |
| **Menu Service** | CRUD, yıldız, fiyat/performans, yorum, curated |
| **Media Service** | GCS upload + eski foto silme |
| **NLP (BERT)** + **YOLO** | ikisi de `ready=200`, modeller yükleniyor |
| **3 Worker** | Rating · NLP · Mail — `XREADGROUP` + `XAUTOCLAIM` + `XACK`, izole consumer group'lar |
| **A1 — Git** | Backend + mobil versiyon kontrolü altında. Sırlar ve 473 MB model ağırlığı repo dışında. |
| **E1 — API Gateway (NGINX)** | `:8080` tek kapı. Tek regex 7 internal ucu kapatır; varsayılan kapalı (`location /` → 404). Rate-limit: auth 1r/s, genel 10r/s. **Mobil buna geçti, telefonda doğrulandı.** |
| **C1 — Internal token** | `shared/internal_auth.py`. 7 uç korundu, 5 çağıran güncellendi. `compare_digest` (timing attack) + fail-closed. |
| **B1 — Test iskeleti** | pytest + httpx (ASGITransport, ağ yok) + ayrı `*_test_db`'ler, gerçek migration'lar, `_test_db` güvenlik kilidi. SMTP/kuyruk `autouse` fixture ile sahte. |
| **C2 — SMTP → kuyruk** | Auth artık mail göndermiyor, `stream:mail`'e iş bırakıyor. `services/auth/mailer.py` silindi; **Auth artık SMTP secret'ı istemiyor.** Kuyruk erişilemezse **503** (best-effort DEĞİL). |
| **C3 — Ortak tüketici + DLQ** | `shared/consumer.py` üç worker'ın ortak döngüsü; `main()` başına ~5 satır. 5 başarısız denemeden sonra iş `stream:*:dlq`'ya taşınır. Teslim sayacı bizde değil **Redis PEL**'de. İnceleme: `python -m scripts.dlq`. |
| **C4 — Refresh rotation** | Her yenilemede refresh token değişir; harcanmış token tekrar gelirse tüm oturumlar kapanır. `/auth/logout-all`. refresh JWT'sine **`jti`** eklendi (yoksa rotasyon kendi yeni token'ını iptal ederdi). `logout` **siler**, rotasyon **işaretler**. |
| **D1 — Tekrarları ortaklaştır** | `shared/db.py` → `Database` sınıfı; dört servisin `db.py`'si 61 → **14 satır**. 55 çağrı yeri hiç değişmedi. `services/business/deps.py` silindi. Net **-297/+37 satır**. |
| **F1 — Dockerfile** | 7 servis + 3 worker, multi-stage + non-root `appuser`. Build bağlamı proje **kökü**. AI imajlarında torch **CPU indeksinden**, HF taban modeli build sırasında indirilip `HF_HUB_OFFLINE=1`. **Konteyner 3 gizli hata yakaladı** (Anaconda host'ta maskeliyormuş): auth'ta `redis`, menu'de `httpx` eksik; worker'lar fastapi çekiyordu → `shared/internal_token.py` ayrıldı. |
| **CHATBOT** | LangGraph + RAG + **30 tool** · salt okunur `chatbot_ro` (INSERT/UPDATE/DELETE yetkisi Postgres seviyesinde yok, canlı doğrulandı). Akış: `rag_check → model ⇄ tools → response_generator`. v1'in 49 tool'unun tamamının yeteneği 30 tool'da. v2'ye özel: `get_nearby_businesses` (PostGIS), `get_businesses_by_district`, `get_business_labels`, `get_businesses_by_category`. `/chatbot/send_prompt` + `/chatbot/transcribe` (Whisper). **+37 test.** |

| **F2 — Compose doğrulaması** (2026-08-22) | **16 konteyner healthy.** Tek kapı 200 · servis portları 8001–8005 host'a kapalı · dışarıdan internal 404 · tokensiz 401 · `/geo/cities` 81 il · hız sınırı 6 istek sonra 503 · LAN IP'den 200. Gerçek bellek **~1,9 GB** (Docker VM 5,5 GB). |
| **F3 — Çalıştırma profilleri** (2026-08-22) | Ağır servisler `profiles:` ile ayrıldı: `ai` (nlp + nlp-worker + food-classification) ve `chatbot`. `docker compose up -d` yalnız çekirdeği kaldırır (~410 MB). Her servise `mem_limit` (tavan, rezervasyon değil). |
| **F4 — Faz 0/1/2 cihaz testi** (2026-08-22) | Kullanıcı telefonda doğruladı. Faz 0 ✅ (#F6 hariç) · Faz 1 ✅ (8/8) · Faz 2 ✅ (7/7 aktif). Backend 135 test yeşil, mobil `assembleDebug` BUILD SUCCESSFUL. |

| **Faz 3 tamamlandi** (2026-08-22) | 16/16 madde. **246 test yesil** (135'ten), **106 disa acik uc**. Yeni: `stream:push` + Push Worker · 8 yeni tablo · 33 chatbot tool'u (30'dan). Ayrintili gerekce: `faz3.md`. |
| **Faz 4: 6/8** (2026-08-22) | #39 CI · #40 yuk testi · #42 mutabakat · #43 OpenAPI · #44 Idempotency · #45 yedekleme ✅. #38, #41 kullanici karariyla ertelendi. |
| **Olcum sonuclari** (2026-08-22) | `docs/olcumler.md`: cache hipotezi CURUDU (bu olcekte gecikme kazanci yok, durustce yazildi); worker replika x2 = **2.5x** (iki bagimsiz kosum); stream izolasyonu sayisal kanitla dogrulandi. Ölçüm 3 gercek hata buldu (bkz. faz4.md). |
| **Ozellik is akisi** (2026-08-22) | `.claude/agents/` 5 -> 8: `ozellik-planlayici` (kesif, KOD YAZMAZ) · `test-ajani` · `kod-denetci` (KOD DEGISTIRMEZ). Yetki tarifle degil **arac listesiyle** kisitli. `uctan-uca-ozellik` skill'i workflow yoneticisi oldu. |

### 1.2 🔴 Kalan eksikler

- ~~Gerçek cihaz doğrulaması yapılmadı.~~ **2026-08-22'de kapandı:** kullanıcı Faz 1 ve
  Faz 2 maddelerini telefonda test etti, çalışıyorlar → **Faz 0, 1 ve 2 ✅** (#F6 hariç).
- **GKE'ye dağıtım yapılmadı.** `deploy/k8s/` manifest'leri yazıldı ama gerçek bir kümeye
  uygulanmadı → **#F6** 🔄. **Faz 0'ın tek açık maddesi budur**; telefon testi bunu kapatmaz.
- **Worker HPA'sı kapalı**: kuyruk derinliği metriği (**#41**, `faz4.md`) yok; CPU ile
  ölçeklemek worker için yanlış sinyaldir (çoğu zaman bekler, CPU düşük görünür).
- ~~Chatbot mobil ekranı denenmedi~~ → **#F3 ✅** (2026-08-22, cihazda çalıştı).
- **#15 (yorum özeti) ve #26 (Whisper) için ölçüm yok**: cihaz testinde çalıştılar ama
  gecikme/maliyet ölçülmedi. Gerekirse `yuk-testi` skill'i ile ayrıca ele alınır.
- **`gateway` konteynerinin `mem_limit`'i yok** — ortak compose şablonunu kullanmadığı için
  sınırsız kaldı. nginx 14 MB yiyor, aciliyeti yok ama tek satırla kapatılır.

### 1.3 Mikroservis uygunluğu — DEĞERLENDİRİLDİ ✅

- **Database-per-service gerçek:** ayrı `*_DB_URL`, ayrı `migrations/`, **cross-DB join yok**.
- Yorum listesi `sender_id` döner, yazar adını mobil User servisinden çözer — doğru sınır.
- **Worker'lar başka servisin DB'sine yazmaz** — sahibinin `internal/...` ucunu HTTP ile çağırır.
- **Event izolasyonu** stream başına doğru; Rating Worker `stream:mail`'i görmez.
- **Hardcoded IP yok**; compose ağı servis adlarını DNS ile çözüyor (doğrulandı).
- Event `{source, target_id}` taşır, **değer taşımaz** → idempotent recompute.

---

## 2. Mimari kararlar (verilmiş, tartışma kapalı)

- PostgreSQL (**database-per-service**), `asyncpg` + **ham SQL — ORM YOK**. Migration: `.sql` + **dbmate**.
- JWT (access + refresh) + SMTP e-posta doğrulama.
- Redis: cache ve kuyruk **ayrı rol**. Kuyruk = Redis Streams + Consumer Group, **iş türü başına ayrı stream**.
- Cronjob yerine **event-driven worker**: Rating · NLP · Mail.
- **Auth ve User AYRI.** `credentials.id == users.user_id == business_id`.
  - ⚠️ **Uygulamada sapma (doğru yönde):** kayıt "senkron orkestrasyon + compensation" DEĞİL.
    Auth yalnızca credential yaratır; profil oluşturma ayrı, token'lı **kişiselleştirme** adımıdır
    (`POST /users`, `POST /businesses`) ve `/me` 404 ile gate edilir. Dağıtık transaction gerekmiyor.
- **API Gateway: NGINX** (özel FastAPI gateway değil). JWT doğrulaması servislerde kalır; gateway
  yalnızca yönlendirme + internal kapatma + rate-limit yapar. **#F6**'da GKE Ingress'e taşınır.
- Medya: Media Service + GCS · Konum: PostGIS · Dağıtım: GKE.
- Mobil: Jetpack Compose + MVVM + Retrofit, Firebase yok, **tek base URL (gateway)**.
- Redis Streams yeterli — **Kafka'ya gerek yok** (bu ölçekte over-engineering).

### 2.1 Outbox analizi — neden gerekmiyor

**Sorun (dual-write):** DB'ye yazmak ile Redis'e event bırakmak iki ayrı işlem. İlki başarılı olup
ikincisi patlarsa veri yazıldı ama kimse haberdar olmadı. Outbox bunu, event'i **aynı transaction
içinde** bir `outbox` tablosuna yazıp ayrı bir süreçle Redis'e aktararak çözer.

Projede üç dual-write noktası var; üçü de farklı davranıyor:

| Akış | `publish` patlarsa ne olur? | Değerlendirme |
|------|------------------------------|----------------|
| **Yıldız / fiyat-performans** (`stream:star`, `stream:price`) | Ortalama o an güncellenmez | ✅ **Kendi kendini onarır.** Worker değeri değil `{source, target_id}` alıyor ve istatistiği **sıfırdan** hesaplıyor. Aynı hedefe gelen sonraki herhangi bir oy kaybolan event'in işini de yapar. |
| **Doğrulama maili** (`stream:mail`) | — | ✅ **Zaten kapalı.** C2'de bilinçli olarak best-effort DEĞİL: `publish` patlarsa uç **503** dönüyor, kullanıcı tekrar deniyor. |
| **Yorum sınıflandırma** (`stream:comment`) | Yorum `classified=false` kalır, `labels` hiç dolmaz | ⚠️ **Tek gerçek boşluk.** Kendi kendini onarmaz. |

**Karar:** tek boşluk için outbox altyapısı (yeni tablo + relay süreci + sıralama/temizlik derdi)
orantısız. Aynı sonucu veren ucuz çözüm **mutabakat taraması** → **#42** (`faz4.md`):

```sql
SELECT id, text FROM menu_comments
WHERE classified = false AND created_at < now() - interval '10 minutes';
```

Unutulmuş yorumları bulur, event'lerini yeniden bırakır. Yazma idempotent (`classified=false`
koşulu) olduğu için çift saymaz. **Cronjob'a dönmez:** olay yolu hâlâ event-driven; bu yalnızca
bir güvenlik ağı.

> Jüri sorarsa doğru cevap: *"Outbox'ı biliyorum; ölçtüm, üç akıştan ikisi idempotent recompute
> ve fail-fast sayesinde zaten korunuyor, kalan tek akış için taramanın maliyeti outbox'tan düşük."*

### 2.2 Ölçüm notu (C2'den — beklenti yanlış çıktı)

"Kayıt ~2 sn → ~50 ms" beklentisi **yanlıştı**. Gerçek ölçümler: `publish` **3 ms** ·
`register` 1.6–2.2 sn · `login` 1.1–1.25 sn · `/health` 0.21 sn (Windows loopback).
Kalan sürenin çoğu **bcrypt** (kasıtlı olarak yavaş). C2'nin kazancı ham gecikme değil:
SMTP round-trip'i istek yolundan çıktı ve **DB transaction'ı dış servisi beklerken açık kalmıyor**.

### 2.3 Ortam notları (tekrar tekrar karşımıza çıkıyor)

- **Port çakışması:** `kavramla` adlı diğer proje **5433** ve **6379** portlarını kullanıyor.
  Lezzet altyapısını kaldırmadan önce onun konteynerleri durdurulmalı (`docker stop kavramla_*`).
- **Konsol kodlaması:** Windows kabuğu cp1254; Python çıktısında `→` gibi karakterler
  `UnicodeEncodeError` veriyor. Log/print'lerde ASCII kullan.
- **Kotlin iç içe yorum tuzağı:** KDoc içinde `/` + `*` dizisi (ör. yol yazarken `/auth/*`)
  **yeni bir yorum açar** ve dosyanın kalanını yutar. Yorumda yol yazarken yıldız kullanma.
- **`.gitignore` satır sonu yorumu desteklemez:** `#` yalnızca satır başında yorumdur.
- **Disk dar — büyük imaj derlemeden ÖNCE ölç.** 2026-08-21'de NLP + YOLO + chatbot
  imajları arka arkaya derlenirken C: **0 byte**'a düştü: Docker daemon çöktü, derleme
  "Input/output error" verdi, `docker ps` kilitlendi, makine yavaşladı. Docker veri diski
  77 GB'a çıkmıştı, büyük kısmı torch/HF indirmelerinin **derleme önbelleği**. Belirti
  "RAM yetmiyor" gibi görünüyor ama sebep disk. Derleme sonrası `docker builder prune -af`.
- **Uzun süren `docker builder prune` daemon'ı meşgul eder** → o sırada **her** docker
  komutu (`ps`, `compose up`) dakikalarca kuyrukta bekler. Aciliyet varsa prune durdurulur.
- **Gradle çıkış kodu yalan söyleyebilir:** disk dolu / daemon sağlıksızken
  `compileDebugKotlin` exit 0 döndürdü ama derleme olmamıştı; eksik import'lar ancak
  kullanıcı uygulamayı çalıştırınca ortaya çıktı. Loga bak: `grep -cE "^e: "` sıfır olmalı
  ve `BUILD SUCCESSFUL` görünmeli; bitirirken `assembleDebug` koştur.
- **Kotlin `setX` tuzağı:** `var commentSort` alanı JVM'de `setCommentSort(String)` üretir;
  aynı adlı fonksiyon "platform declaration clash" verir. Projede `selectX` deseni kullanılır.

---

## 3. Açık kalan kararlar

- **Faz 3 mobil tasarım dili: B — BİLGİ YOĞUN** *(2026-08-22, kullanıcı seçimi)*
  Kampanya akışında üç alternatif sunuldu, **B seçildi**: filtre çipleri, kompakt kartlar,
  meta satırı (puan · mesafe), ilerleme çubuğu, aciliyette kırmızı.
  Bu artık Faz 3'ün TÜM ekranları için tasarım dilidir — her ekranda yeniden 3 alternatif
  sunulmuyor; yalnızca düzen kararı gerçekten ayrışan yerlerde seçenek çıkarılır.
  Figma: `4Xgb6kXcquwIrhgyHZtjUB` sayfa `0:1` · Uygulama: `mobil-compose`

  **Faz 3'ün 8 ekranı B dilinde TASARLANDI** (12 çerçeve, hepsi Auto Layout'lu ve
  düzenlenebilir): kampanya akışı (A/B/C + boş durum) · koleksiyon liste + sıralı detay ·
  profil istatistik/rozet · diyet filtresi alt sayfası · soru-cevap · popüler saatler ·
  sıralama şeffaflığı · OCR menü kaplaması.

  **UYGULAMANIN TÜM EKRANLARI B dilinde TASARLANDI** *(2026-08-22)* — aynı Figma
  dosyasında **34 yeni çerçeve**, dosya toplamı **46**. Satırlar (canvas y):
  `1600` kimlik akışı 8 · `2900` kullanıcı tarafı 8 · `4600` işletme tarafı 10 ·
  `6100` boş/yükleniyor/hata durumları 8. Her satırın üstünde ETIKET metni var.
  Ekranlar `navigation/Routes.kt`'deki **24 rotanın tamamını** karşılar (işletme
  kişiselleştirme sihirbazı 3 çerçeveye, chatbot kullanıcı/işletme görünümüne ayrıldı).
  Metinler ekran kodundaki gerçek Türkçe dizelerden alındı, uydurulmadı.
  Sıradaki: Compose uygulaması (`mobil-compose` + `ekran-dilimi`), ekran ekran.

- **SMTP sağlayıcı:** geliştirmede Gmail app-password, prod'da kurumsal relay?
- **`menu_statistic[3]` mantığı** netleştirilecek (v1 Menu_Cronjob mantığı gözden geçirilerek).
- **Chatbot read-model:** şu an `chatbot_ro` ile DOĞRUDAN okuma. Ölçek sorun olursa read replica'ya
  geçilebilir; şimdilik gerek yok.
- **Mobilde `HOST` → BuildConfig:** `RetrofitClient.kt`'de LAN IP sabit. Dağıtımda `BuildConfig`
  (debug/release) ile gelir.
- **Menu → Business `/internal/business-ids` bağımlılığı:** Business düşerse Menu'nün `curated` ucu
  da düşer. Timeout + graceful degradation eklenmeli.
  (Son turda genişledi: `price-index` ve `by-category` de aynı ucu kullanıyor. `by-category`
  hata durumunda **ülke geneline düşüyor** — yani orada zaten graceful; `price-index` 503 dönüyor.)
- **Moderasyon arayüzü yok:** #3'ün bildirim kuyruğu ve karar ucu **internal**; şu an ancak
  `curl` ile yönetiliyor. Bilinçli: yönetim paneli bu projenin kapsamında değil (`RAKIP_ANALIZI.md` §5).

### 3.1 Denenip GERİ ALINAN: Figma login/register tasarımı (2026-08-11)

Bir Figma UI kit'inden (`Restaurant Booking`) login/register düzeni + 3 tanıtım ekranı uygulandı,
**beğenilmedi ve commit'lenmeden geri alındı.** Tekrar denenirse bilinmesi gerekenler:

- **Community dosyaları MCP ile okunamaz** — Figma MCP *edit* yetkisi ister, Community dosyaları
  salt görüntülemedir. Çözüm: dosyayı **kişisel Drafts'a** kopyalamak (takıma değil).
- Uygulanan düzen: koyu hero + alttan yükselen beyaz sayfa (köşe 36) + sekme (Giriş yap /
  Hesap oluştur) + etiket-üstte alanlar.
- Uyarlama gerekmişti: Figma'da **"Full Name" alanı** var (v2'de yok), **rol seçimi yok**
  (v2'de zorunlu), tanıtım metinleri **sipariş uygulamasına** ait (Lezzet Kapısı sipariş almaz).
- **Ders:** ekran tasarımını kodlamadan önce **görsel onay al**. `rule.md`'deki "3 seçenek" kuralı
  hazır tasarım verildiğinde devreye girmiyor sanılmıştı; yine de önce nasıl görüneceğini göstermek gerekiyor.

---

## 4. İlgili dosyalar

`RAKIP_ANALIZI.md` (merkez pano) · `faz0.md`–`faz4.md` (madde ayrıntıları) ·
`backend.md` · `mobil.md` · `veri_modeli.md` · `mimari.md` · `rule.md` · `legacy_analiz.md`
