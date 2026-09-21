# Lezzet Kapısı v2 — Backend Mimari & Teknoloji Rehberi

> Bu dosya, **LezzetKapisiv2Backend** projesinin tek doğruluk kaynağıdır (single source of truth).
> Her backend `CLAUDE.md` bu dosyayı `@` ile içine aktarır. Backend'de bir karar verilmeden önce buraya bakılır.

---

## 1. Projenin Amacı

Lezzet Kapısı, kullanıcıların **işletmelere ve menü (yemek) öğelerine**:
- **Yıldız puanı** (0–5) verebildiği,
- **Yorum** yazabildiği,
- **Fiyat/performans** (0–10) puanı verebildiği,

bir yemek & işletme değerlendirme platformudur. İki tip hesap vardır: **Kullanıcı (User)** ve **İşletme (Business)**.

Platform ayrıca 3 yapay zekâ yeteneği sunar:
1. **Yorum Sınıflandırma** — Türkçe BERT çok-etiketli model (8 etiket).
2. **Yemek Görsel Tanıma** — YOLO ile fotoğraftan yemek kategorisi tespiti.
3. **Chatbot** — LangGraph tabanlı, tool-calling + RAG yapan yemek/işletme asistanı.

---

## 2. v1 → v2 Teknoloji Geçişi (KRİTİK)

| Konu | v1 (Eski) | v2 (Yeni Hedef) |
|------|-----------|-----------------|
| Veritabanı | Firebase Firestore (NoSQL) | **PostgreSQL** (ilişkisel, service-per-database) |
| Kimlik doğrulama | Firebase Auth (ID token) | **JWT** (access + refresh token, bcrypt) |
| Cache | Yok | **Redis** (cache-aside + TTL + event invalidation) — cache ve kuyruk **ayrı Redis rolü** |
| Zamanlı işler | 2 adet Cronjob (5 dk'da bir polling) | **Redis Streams + Consumer Group** (event-driven worker'lar, iş türü başına ayrı stream/kanal) |
| E-posta | Yok | **SMTP (`smtplib`)** — Mail Worker ile doğrulama kodu + hoş geldin maili |
| ORM | — | **YOK** — `asyncpg` ile ham SQL (sorgular elle yazılır) |
| Medya/foto | Firebase Storage | **Media Service + Google Cloud Storage (GCS)** |
| Mimari | Yarı-mikroservis (7 FastAPI + ortak Firestore) | **Tam mikroservis** (bağımsız DB, API Gateway, event bus) |
| Dağıtım | Lokal / elle çalıştırma (hardcoded IP) | **Google Kubernetes Engine (GKE)** + Ingress |

> **En önemli ilke:** Proje **kesinlikle mikroservis mimarisine uygun** olacak. Her servis kendi verisine sahiptir (database-per-service), servisler birbirinin veritabanına doğrudan dokunmaz; iletişim **HTTP (senkron)** veya **Redis event/queue (asenkron)** üzerinden olur.

---

## 3. Teknoloji Yığını (v2)

- **Dil/Framework:** Python 3.12 + **FastAPI** + Uvicorn (mevcut ekip bilgisiyle uyumlu; v1 de FastAPI).
- **Veritabanı:** PostgreSQL 16 + **PostGIS** (coğrafi/konum sorguları), **`asyncpg`** sürücüsü ile **ham SQL** — **ORM (SQLAlchemy) KULLANILMAZ**, sorgular elle yazılır. Migration: versiyonlu `.sql` dosyaları + hafif runner (**`dbmate`** veya **`yoyo-migrations`**; Alembic yok).
- **Cache & Event Bus:** Redis 7. **İki ayrı rol** (bkz. §6): (a) **Cache Redis** (`allkeys-lru`), (b) **Queue Redis** (`noeviction`, AOF). Kuyruk mekanizması: **Redis Streams + Consumer Group** (kalıcı, ACK, retry); **her iş türü ayrı stream/kanal** → her worker yalnızca kendi stream'ini okur.
- **Kimlik:** JWT (`PyJWT`), şifre hash `bcrypt`/`passlib`.
- **E-posta:** Python **`smtplib`** (SMTP) — e-posta doğrulama kodu ve hoş geldin maili **Mail Worker** üzerinden asenkron gönderilir (istek SMTP'yi beklemez).
- **Nesne depolama:** Google Cloud Storage (`google-cloud-storage`).
- **AI:** PyTorch + HuggingFace Transformers (BERT `dbmdz/bert-base-turkish-cased`), Ultralytics YOLO, LangGraph + LangChain + Chroma + OpenAI.
- **Container:** Docker, her servis için ayrı imaj.
- **Orkestrasyon:** Kubernetes (GKE), Ingress (NGINX veya GKE Ingress), Secret & ConfigMap.

---

## 4. Mikroservis Listesi (v2)

> Detaylı şema için `mimari.md` dosyasına bakın.

| # | Servis | Sorumluluk | Kendi DB'si | Senkron/Asenkron |
|---|--------|------------|-------------|-------------------|
| 1 | **API Gateway** | Tek giriş noktası, routing, JWT doğrulama, rate-limit | — | — |
| 2 | **Auth Service** | Kayıt (user/business), login, JWT üret/yenile, şifre, **e-posta doğrulama (kod üret + kontrol)** | `auth_db` | Senkron + mail event üretir |
| 3 | **User Service** | Kullanıcı profili, şehir, tercihler | `user_db` | Senkron |
| 4 | **Business Service** | İşletme profili + **konum (PostGIS: harita + yakınımdaki)** + işletme yorumları + yıldızları + istatistik | `business_db` | Senkron + event üretir |
| 5 | **Menu Service** | Yemek (menü) öğeleri + menü yorumları + menü yıldızları + fiyat/performans | `menu_db` | Senkron + event üretir |
| 6 | **Media Service** | Foto yükleme/silme → GCS, imzalı URL döndürür | `media_db` (opsiyonel meta) | Senkron |
| 7 | **Notification / Mail Service** | E-posta şablonları + SMTP gönderim API'si (opsiyonel; asıl gönderim Mail Worker'da) | `notification_db` (opsiyonel log) | Senkron + Mail Worker |
| 8 | **NLP / Comment Classification** | Türkçe BERT çok-etiketli sınıflandırma (worker + HTTP) | — | Asenkron worker |
| 9 | **Food Classification** | YOLO görselden yemek kategorisi | — | Senkron |
| 10 | **Chatbot Service** | LangGraph agent + RAG (PostgreSQL'e sorgu) | Chroma (vektör) | Senkron |

**Worker'lar (asenkron tüketiciler — her biri KENDİ stream'ini okur):**

| Worker | Dinlediği Stream(ler) | Görevi |
|--------|-----------------------|--------|
| **Rating Worker** | `stream:star`, `stream:price` | Ortalama yıldız & fiyat/performans hesabı, cache invalidate |
| **NLP Worker** | `stream:comment` | BERT ile 8 etiket, `labels` güncelle, cache invalidate |
| **Mail Worker** | `stream:mail` | `smtplib` (SMTP) ile doğrulama kodu & hoş geldin maili gönder |

> **İzolasyon garantisi:** Rating Worker `stream:mail`/`stream:comment`'i **hiç okumaz**. Her worker yalnızca abone olduğu stream'i tüketir (bkz. §5.1). İş türü karışmaz.

---

## 5. Cronjob → Redis Kuyruğu Dönüşümü (KRİTİK TASARIM)

**v1'deki problem:** `Business_Cronjob` ve `Menu_Cronjob` her **5 dakikada bir** tüm koleksiyonu tarayıp (`classified == False`, `calculate == False`) işliyordu. Bu:
- Gereksiz tarama (poll) yükü yaratıyor,
- Gecikmeli (max 5 dk) sonuç veriyor,
- Ölçeklenemiyor.

**v2 çözümü — Event-driven (Redis kuyruğu):**

1. **Yıldız hesaplama akışı:**
   - Kullanıcı yıldız verir → Business/Menu Service DB'ye yazar → Redis'e `star.created` **event**'i push eder.
   - **Rating Worker** event'i tüketir → ilgili işletme/menü için `average_star`, `count_star`, `total_star` günceller → ilgili Redis cache'ini invalidate eder.

2. **Yorum sınıflandırma akışı:**
   - Kullanıcı yorum yazar → Service DB'ye yazar → Redis'e `comment.created` event'i push eder.
   - **NLP Worker** event'i tüketir → BERT ile etiketleri hesaplar → yorumu günceller, işletme/menü `labels` alanını günceller → cache invalidate.

3. **Fiyat/performans:** aynı desen — `price_performance.created` event'i → Rating Worker.

4. **E-posta akışı:** Auth Service → `stream:mail`'e iş atar (`mail.verification` / `mail.welcome`) → **Mail Worker** tüketir → `smtplib` ile gönderir.

**Avantaj:** Anlık işleme, gereksiz polling yok, worker'lar bağımsız ölçeklenir, retry/DLQ (dead-letter queue) ile hata dayanıklılığı.

### 5.1 Kanal / Routing İzolasyonu (Worker'lar birbirinin işini ALMAZ)

**Soru:** Tek kuyrukta her worker her işi mi alır? **Cevap: HAYIR.** İş türleri ayrılır; her worker yalnızca kendi kanalına abone olur.

Redis'te 3 mekanizma vardır:

| Mekanizma | İzolasyon | Kalıcı? | Değerlendirme |
|-----------|-----------|---------|----------------|
| **Pub/Sub** | Kanal (channel) var | ❌ Abone yoksa mesaj **kaybolur** | Task queue için **uygun değil** |
| **Ayrı List** (`BLPOP queue:x`) | Her iş türü = ayrı liste | ✅ | Basit, iş görür |
| **Streams + Consumer Group** | Her konu = ayrı stream | ✅ + **ACK / retry / pending** | ✅ **SEÇİLEN** |

**Tasarım — her iş türü ayrı stream:**
```
stream:star     ─→ Rating Worker (consumer group: cg-rating)
stream:price    ─→ Rating Worker (cg-rating)
stream:comment  ─→ NLP Worker    (consumer group: cg-nlp)
stream:mail     ─→ Mail Worker   (consumer group: cg-mail)
```
- Her worker **sadece kendi stream'ini** `XREADGROUP` ile okur → Rating Worker `stream:mail`'i asla görmez.
- **Consumer Group** sayesinde aynı türden işi birden çok worker replikası **paylaşarak** işler (yük dağıtımı), ama başka türden işi almaz.
- İş bitince `XACK`; hata olursa mesaj **pending** kalır → retry; kalıcı hata → DLQ stream'ine taşınır.

> Framework istenirse **Celery named queues** (`celery worker -Q rating`) aynı izolasyonu sağlar. Ham SQL tercihiyle uyumlu olduğu için **native Redis Streams** birincil öneridir. İş **idempotent** olmalı (aynı event iki kez gelse sonuç bozulmamalı).

---

## 6. Redis Topolojisi & Cache Stratejisi

### 6.1 Kaç Redis? → Cache ve Kuyruk AYRILIR (kritik)
Tek Redis teknik olarak ikisini de yapar ama **eviction politikası çakışır**:
- **Cache Redis** → `maxmemory-policy allkeys-lru` (yer dolunca eski key'leri at; veri kaybı sorun değil).
- **Queue Redis** → `maxmemory-policy noeviction` + **AOF açık** (işler ASLA silinmemeli; yoksa cache baskısı kuyruğu uçurur).

**Öneri:**
- **Prod:** iki ayrı rol/instance (GKE'de iki Memorystore veya iki Redis Deployment).
- **Küçük başlangıç:** tek instance'ta ayrı **logical DB** (DB 0 = cache, DB 1 = kuyruk) ile idare edilebilir, ama prod'da fiziksel/mantıksal olarak ayır.
- **Ölçek/HA:** tek Redis 100k+ ops/sn kaldırır; yüksek erişilebilirlik için **replica + otomatik failover** (Memorystore HA tier). Business/User yoğun cache trafiği bu sayede rahat taşınır.

### 6.2 Cache Stratejisi
- **Desen:** Cache-aside (lazy loading).
- **Cache'lenecekler:** **kullanıcı (user) bilgisi**, **işletme (business) bilgisi/detayı**, işletme & menü listeleri, leaderboard'lar (en yüksek puan / en çok yorum / en ucuz / en iyi F-P), şehir & kategori listesi. (Yoğun okunan `user`/`business` verisi öncelikli cache adayıdır.)
- **Anahtar formatı:** `user:{id}`, `business:{id}`, `business:list:city:{plate}`, `menu:list:business:{id}`, `leaderboard:top_rated:{city}` vb.
- **TTL:** okuma-ağırlıklı listelerde 60–300 sn; detaylarda event-based invalidation.
- **Invalidation:** ilgili event (star/comment/price/profil-güncelleme) işlendiğinde ilgili anahtarlar silinir.

---

## 7. Kimlik Doğrulama (JWT)

- **Auth Service** login'de `access_token` (kısa ömür, ~15 dk) + `refresh_token` (uzun ömür) üretir.
- Token payload: `sub` (user_id/business_id), `role` (`user` | `business`), `exp`, `iat`.
- **API Gateway** her istekte `Authorization: Bearer <token>` doğrular; geçersizse 401.
- Servisler token'ı Gateway'den gelen doğrulanmış kimlik (header: `X-User-Id`, `X-Role`) ile alır — her serviste tekrar tam doğrulama yerine imzalı iç iletişim.
- v1'deki `verify_token` (Firebase) tamamen kaldırılır; yerini JWT doğrulama dependency'si alır.
- **Yetki kuralı (v1'den taşınır):** bir işlem yapan kişi (`sub`) ile `sender_id` eşleşmezse **403**.
- **E-posta doğrulanmadan** kritik işlemlere izin verilmez (`email_verified=true` şartı).

---

## 7.1 E-posta Doğrulama & Hoş Geldin Maili (SMTP)

**Akış (Auth Service + Mail Worker):**
1. **Kayıt:** Auth Service `credentials`'a `email_verified=false` yazar → **6 haneli kod** üretir → **Cache/Queue Redis'e TTL ile** koyar: `verify:{email} = kod` (TTL ~10 dk) → `stream:mail`'e `mail.verification` işi atar.
2. **Kod maili:** **Mail Worker** `stream:mail`'i tüketir → `smtplib` (SMTP) ile kodu kullanıcıya gönderir. (İstek SMTP'yi beklemez → hızlı yanıt.)
3. **Doğrulama:** Kullanıcı kodu girer → Auth Service Redis'teki `verify:{email}` ile karşılaştırır → eşleşirse `email_verified=true` yapar, koddu Redis'ten siler.
4. **Hoş geldin:** Doğrulama başarılı olunca Auth Service `stream:mail`'e `mail.welcome` işi atar → **Mail Worker** "Lezzet Kapısı'na hoş geldin" mailini gönderir.

**Notlar:**
- SMTP kimlik bilgileri (host, port, kullanıcı, app-password) **K8s Secret / env** ile — repoya yazılmaz.
- Kod tek kullanımlık; yanlış deneme sayısı sınırlı (brute-force koruması, Redis sayaç).
- Prod'da gönderim için Gmail SMTP yerine kurumsal SMTP / SendGrid-benzeri relay tercih edilebilir; kütüphane yine `smtplib`.

---

## 7.2 Konum / Coğrafi Özellik (PostGIS) — YENİ

İşletmeler v1'de yalnızca `city` (plaka) tutuyordu. v2'de **tam konum** eklenir (Business Service, `business_db`).

- **Alanlar:** `latitude`, `longitude`, `address`, `district` + PostGIS `location geography(Point, 4326)` (+ GIST index). Bkz. `veri_modeli.md`.

**Adres girişi — iki katman (karıştırma):**
1. **Yapısal (il → ilçe, cascading):** referans tablolar `cities` (81 il) + `districts`. Cascading akış:
   - `GET /geo/cities` → 81 il (read-only, **Redis'te kalıcı cache** + client cache).
   - Kullanıcı il seçer → `GET /geo/districts?plate=06` → **sadece o ilin ilçeleri** yüklenir.
   - Sonuç: okunur/filtrelenebilir adres (ör. "Ankara / Çankaya"). `businesses.city` (plate) + `businesses.district`.
2. **Coğrafi nokta (harita pin):** işletme haritada tam noktayı işaretler → `latitude/longitude` → `location = ST_MakePoint(lng, lat)::geography`. PostGIS'in mesafe/yakınlık sorguları bunu kullanır.
   - (Opsiyonel, sonraki faz: pin bırakınca **reverse-geocoding** ile il/ilçe otomatik doldurma — Google Geocoding API.)

> `/geo/*` endpoint'leri Business Service tarafından sunulur (yeni servis açılmaz); veri statik olduğu için Redis'te uzun TTL ile cache'lenir.

**İşletme keşfi — iki yol:**
- **Yapısal filtre:** `WHERE city=:plate AND district=:d` (il/ilçe seçimiyle).
- **Yakınımdakiler:** `GET /business-api/nearby?lat=&lng=&radius=` → `ST_DWithin` ile yarıçap içi, `ST_Distance` ile mesafeye göre sıralı.
- **Kullanım:** işletme sayfasında harita + yol tarifi; ana akışta "yakınımdaki işletmeler"; kartlarda mesafe; Chatbot'a konum tool'u ("yakınımdaki en iyi dönerci").
- **Cache:** konuma özel sorgular düz cache'lenmez; gerekirse **geohash hücresi** başına cache (sonraki optimizasyon).
- **Chatbot:** `get_nearby_businesses(lat, lng, radius)` benzeri bir tool ile konum-bazlı öneri (Business servisinin internal HTTP ucu üzerinden, PostGIS orada çalışır).

---

## 8. Domain Kuralları (v1'den korunacak iş mantığı)

- **Yıldız:** işletme 0–5, menü 0–5. Bir kullanıcı bir hedefe **tek** oy verir (upsert); oyunu değiştirebilir. Eski oy hesaba katıldıysa (`calculate=True`), yeni oyda toplamdan düşülüp yeniden eklenir. v2'de bu `calculate` bayrağı yerine **event + idempotent yeniden hesap** ile çözülür.
- **Fiyat/performans:** menü için 0–10, kullanıcı başına tek (upsert).
- **Yorum:** yazılır, önce `classified=False`, worker sınıflandırır. Silinince işletme/menü `labels` sayaçlarından düşülür ve `count_comments` azalır.
- **İşletme etiketleri (`labels[8]`):** BERT etiket indeksleriyle sayaç: `[hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz]`.
- **Menü istatistiği (`menu_statistic[3]`):** `[olumlu, fiyat_problemi(label=6), belirsiz]` mantığı (v1 Menu_Cronjob mantığı gözden geçirilerek netleştirilecek).
- **NLP etiketleri:** `hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz` — eşik `> 0.5`, hiçbiri geçmezse `[7]` (belirsiz).
- **YOLO:** `conf > 0.5` olan sınıflar, `cls+1` olarak döndürülür.

---

## 9. Servisler Arası İletişim

- **Senkron:** Mobil → API Gateway → ilgili servis (HTTP/JSON). Servisler arası zorunlu senkron çağrılar için iç HTTP (örn. Chatbot → Menu/Business Service internal uçları — doğrudan DB read-model DENENMİŞ ve F3-F4'te mimari denetimle kapatılmıştı, artık kullanılmıyor).
- **Asenkron:** Redis Streams/queue üzerinden event yayınlama (`star.created`, `comment.created`, `price_performance.created`, `comment.deleted`).
- **Hardcoded IP YASAK.** v1'de `http://10.113.158.102:5758` gibi sabit IP'ler vardı. v2'de servisler **Kubernetes Service DNS adı** (örn. `http://nlp-service:8000`) ve **env/ConfigMap** ile çözülür.

---

## 10. Klasör/Repo Yapısı (Önerilen)

```
LezzetKapisiv2Backend/
├── gateway/                # API Gateway
├── services/
│   ├── auth/               # Auth Service (JWT)
│   ├── user/               # User Service
│   ├── business/           # Business Service
│   ├── menu/               # Menu Service
│   ├── media/              # Media Service (GCS)
│   ├── notification/       # Notification/Mail Service (SMTP şablon + API)
│   ├── nlp/                # Comment Classification (BERT)
│   ├── food-classification/# YOLO
│   └── chatbot/            # LangGraph + RAG
├── workers/
│   ├── rating-worker/      # stream:star + stream:price → ortalama/F-P hesap
│   ├── nlp-worker/         # stream:comment → BERT sınıflandırma
│   └── mail-worker/        # stream:mail → smtplib ile e-posta gönderimi
├── libs/                   # Ortak kod: db(asyncpg), jwt, redis_cache, event_bus, events, logging, config
│   └── common/
├── deploy/
│   ├── k8s/                # Deployment/Service/Ingress/Secret manifest'leri
│   └── docker/             # Ortak Dockerfile'lar
├── requirements-base.txt   # (ops.) ortak temel paketler — servisler -r ile çağırır
├── Makefile                # migrate / run / test kısayolları
└── docker-compose.yml      # Lokal: postgres + redis-cache + redis-queue + servisler
```

**Monorepo** kullanılır; ama her servis/worker **bağımsız deploy edilir** ve **KENDİ `requirements.txt` + Dockerfile'ına** sahiptir (örn. `nlp` torch içerir, `gateway` içermez → imajlar karışmaz, küçük kalır). `libs/` bir paket değil ortak koddur; her Dockerfile `libs/`'i imaja **kopyalar** (`from libs.common... import`).

Her servis kendi içinde katmanlı — `services/auth/` örneği:
```
services/auth/
├── app/
│   ├── main.py             # FastAPI app + router include + lifespan (db/redis pool)
│   ├── config.py           # env (pydantic-settings)
│   ├── deps.py             # DI: get_db, get_redis, JWT doğrulama
│   ├── routers/            # HTTP endpoint'leri
│   ├── schemas/            # Pydantic (istek/yanıt doğrulama — ORM değil)
│   ├── services/           # iş mantığı
│   ├── repository/         # HAM SQL (asyncpg)
│   └── events/             # publisher (XADD → stream:mail)
├── migrations/             # versiyonlu .sql (dbmate/yoyo)
├── tests/
├── Dockerfile
├── requirements.txt        # ← SERVİSE ÖZEL bağımlılıklar
└── .env.example
```
Akış: `router → deps(JWT) → service → repository(ham SQL) → PostgreSQL`; gerekirse `events/publisher → Queue Redis`.
Worker'lar benzer: `app/main.py` (consumer döngüsü) · `consumer.py` (XREADGROUP + XACK + XAUTOCLAIM) · `handlers/` · kendi `requirements.txt` + `Dockerfile`.

---

## 11. GKE / Dağıtım Notları

- Her mikroservis → ayrı **Deployment** + **Service** (ClusterIP).
- Dış erişim → **Ingress** (path bazlı routing: `/auth`, `/business-api`, `/menu-api`, `/chatbot`, `/media`, ...).
- **Cloud SQL (PostgreSQL)** yönetilen örnek + Cloud SQL Auth Proxy sidecar, veya self-managed Postgres.
- **Memorystore (Redis)** yönetilen Redis.
- Gizli bilgiler (DB şifresi, JWT secret, GCS service account, OpenAI key) → **Kubernetes Secret** (v1'deki gibi repo'ya `firebase_connect.json` **koymak yasak**).
- GCS erişimi → **Workload Identity** (service account JSON gömme yerine).
- Worker'lar → ayrı Deployment (HPA ile kuyruk derinliğine göre ölçek).

---

## 12. Güvenlik / Temizlik Kuralları

- v1'de repo'da açıkta duran `firebase_connect.json`, `connect_firebase.json` gibi kimlik dosyaları **v2'ye taşınmayacak**; gizli bilgiler yalnızca Secret/env ile.
- `.venv` klasörleri repoya girmez (`.gitignore`).
- Tüm dış konfig (DB URL, Redis URL, servis URL'leri, bucket adı) **environment variable** ile.

---

## 13. AI Servisleri Detayı

- **NLP (Comment Classification):** `BertMultiLabel` modeli, `best_model.pt`, tokenizer `dbmdz/bert-base-turkish-cased`, `max_length=128`, sigmoid çıkış, eşik 0.5. Girdi metni `clean_text` ile temizlenir. Ağır model → ayrı pod, kuyruktan beslenir.
- **Food Classification:** Ultralytics YOLO, RGB görsel, `conf > 0.5`. Menü foto eklerken kategori önerisi için mobil tarafından çağrılır.
- **Chatbot:** `gpt-4o-mini`, `bind_tools` ile ~50 tool (işletme/yemek/şehir/kategori sorguları, karşılaştırma), Chroma vektör DB + `text-embedding-3-small`, query expansion, RAG eşiği 0.55, Whisper (`gpt-4o-mini-transcribe`) ile ses→metin. ⚠️ v1'de Firestore idi; v2'de önce PostgreSQL'e (`chatbot_ro` roluyle Business/Menu DB'lerine DOĞRUDAN salt-okunur bağlantı) taşındı, ama bu database-per-service kuralını ihlal ediyordu — bir mimari denetimde yakalandı ve F3-F4'te kapatıldı: tool'lar artık Business/Menu Service'in **internal HTTP uçlarını** çağırıyor, chatbot'un Postgres'e hiçbir bağlantısı yok, `chatbot_ro` rolü veritabanından silindi.

---

## 14. İlgili Dosyalar

- Mobil taraf: `[[mobil]]` (`mobil.md`)
- Mimari şema: `mimari.md`
- Veri modeli (PostgreSQL): `veri_modeli.md`
- Eski proje analizi: `legacy_analiz.md`
- Ana yol haritası (tek doğruluk kaynağı): `RAKIP_ANALIZI.md`
- Çalışma kuralları: `rule.md`
