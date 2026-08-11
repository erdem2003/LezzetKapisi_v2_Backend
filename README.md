# Lezzet Kapısı v2 — Backend

Kullanıcıların **işletmeleri ve yemekleri** yıldızla puanladığı, yorumladığı ve
**fiyat/performans** değerlendirmesi yaptığı platformun mikroservis backend'i.

> Sipariş uygulaması **değildir** — yemek satmaz, sipariş almaz.
> Amacı keşif ve objektif değerlendirmedir.

Bartın Üniversitesi Bilgisayar Mühendisliği bitirme projesi.
Mobil istemci ayrı repoda (Kotlin + Jetpack Compose).

---

## İçindekiler

- [Genel mimari](#genel-mimari)
- [Servisler](#servisler)
- [Veri: database-per-service](#veri-database-per-service)
- [Redis: iki ayrı rol](#redis-iki-ayrı-rol)
- [Event akışı: bir yıldız verildiğinde ne olur?](#event-akışı-bir-yıldız-verildiğinde-ne-olur)
- [DLQ: zehirli mesaj koruması](#dlq-zehirli-mesaj-koruması)
- [Kimlik doğrulama](#kimlik-doğrulama)
- [Güvenlik katmanları](#güvenlik-katmanları)
- [Chatbot mimarisi](#chatbot-mimarisi)
- [Yapay zekâ servisleri](#yapay-zekâ-servisleri)
- [Kurulum](#kurulum)
- [Testler](#testler)
- [Klasör yapısı](#klasör-yapısı)
- [Teknoloji yığını](#teknoloji-yığını)

---

## Genel mimari

Mobil uygulama servislerin portlarını **bilmez**. Tüm trafik tek kapıdan
(API Gateway) girer; gateway yolu okuyup doğru servise yönlendirir.

```mermaid
graph TB
    M["📱 Mobil<br/>(Kotlin · Compose)"]

    GW["🚪 API Gateway · NGINX :8080<br/>yönlendirme · rate-limit · internal uçları kapatma"]

    subgraph SVC["Servisler"]
        AUTH["Auth<br/>JWT · doğrulama kodu"]
        USER["User<br/>profil"]
        BIZ["Business<br/>CRUD · PostGIS · geo"]
        MENU["Menu<br/>yemek · fiyat/perf"]
        MEDIA["Media<br/>GCS yükleme"]
        CHAT["Chatbot<br/>LangGraph · RAG"]
        YOLO["Food Classification<br/>YOLO"]
        NLP["NLP<br/>Türkçe BERT"]
    end

    subgraph WRK["Worker'lar"]
        RW["Rating Worker"]
        NW["NLP Worker"]
        MW["Mail Worker"]
    end

    PG[("PostgreSQL 16 + PostGIS<br/>auth_db · user_db<br/>business_db · menu_db")]
    RC[("Redis · CACHE<br/>allkeys-lru")]
    RQ[("Redis · QUEUE<br/>noeviction + AOF")]
    GCS["☁️ Google Cloud Storage"]
    SMTP["✉️ SMTP"]
    OAI["🤖 OpenAI"]

    M --> GW
    GW --> AUTH & USER & BIZ & MENU & MEDIA & CHAT & YOLO

    AUTH & USER & BIZ & MENU --> PG
    CHAT -.salt okunur.-> PG
    BIZ & MENU --> RC
    AUTH & USER & BIZ & MENU -- "iş bırakır" --> RQ
    RQ -- "iş tüketir" --> RW & NW & MW

    RW -- "yeniden hesapla (HTTP)" --> BIZ & MENU
    NW -- "sınıflandır" --> NLP
    NW -- "etiketleri yaz" --> BIZ & MENU
    MW --> SMTP
    MEDIA --> GCS
    CHAT --> OAI

    style GW fill:#2d6a4f,color:#fff
    style RQ fill:#7f4f24,color:#fff
    style RC fill:#457b9d,color:#fff
    style PG fill:#1d3557,color:#fff
```

**Kritik ilke:** hiçbir servis başka servisin veritabanına yazmaz.
Worker'lar bile veriyi doğrudan değiştirmez — sahibinin `internal` HTTP ucunu çağırır.

---

## Servisler

| Servis | Port* | Uç | Sorumluluk | DB |
|---|---|---|---|---|
| **Gateway** | 8080 | — | Tek giriş, routing, rate-limit, internal kapatma | — |
| **Auth** | 8001 | 8 | Kayıt, e-posta doğrulama, JWT üret/yenile/iptal | `auth_db` |
| **Business** | 8002 | 18 | İşletme CRUD, yıldız, yorum, **PostGIS yakınlık**, il/ilçe | `business_db` |
| **Media** | 8003 | 1 | Foto yükleme → GCS, eski fotoyu silme | — |
| **Food Classification** | 8004 | 1 | YOLO ile fotoğraftan yemek kategorisi | — |
| **Menu** | 8005 | 16 | Yemek CRUD, yıldız, **fiyat/performans**, yorum | `menu_db` |
| **User** | 8006 | 4 | Kullanıcı profili | `user_db` |
| **NLP** | 8007 | 1 | Türkçe BERT çok-etiketli yorum sınıflandırma | — |
| **Chatbot** | 8008 | 2 | LangGraph agent + RAG + 30 tool | *(salt okunur)* |

<sub>* Geliştirme portları. Konteynerde hepsi **8000** dinler; dışarı açılan tek port gateway'inkidir.</sub>

**Worker'lar** (HTTP sunucusu değil, kuyruktan beslenir):

| Worker | Dinlediği stream | Görevi |
|---|---|---|
| **Rating Worker** | `stream:star` · `stream:price` | Ortalama yıldız ve fiyat/performansı yeniden hesaplatır |
| **NLP Worker** | `stream:comment` | BERT ile 8 etiket çıkarır, `labels` sayaçlarını güncelletir |
| **Mail Worker** | `stream:mail` | Doğrulama kodu ve hoş geldin e-postasını gönderir |

---

## Veri: database-per-service

Tek PostgreSQL örneği, ama **her servise ayrı veritabanı**. Servisler arası
`JOIN` yok, cross-database foreign key yok.

```mermaid
graph LR
    subgraph auth_db
        CRED["credentials<br/>email · password_hash · role<br/>email_verified"]
        EV["email_verifications"]
        RT["refresh_tokens"]
    end
    subgraph user_db
        U["users<br/>username · city · gender"]
    end
    subgraph business_db
        B["businesses<br/>+ location geography(Point)"]
        BS["business_stats<br/>average_star · labels[8]"]
        BST["business_stars"]
        BC["business_comments"]
        GEO["cities (81) · districts"]
    end
    subgraph menu_db
        MI["menu_items<br/>category_ids[]"]
        MS["menu_stats<br/>average_star<br/>average_price_performance"]
        MST["menu_stars"]
        PP["price_performance"]
        MC["menu_comments"]
        FC["food_categories (22)"]
    end

    CRED -. "id = business_id<br/>(uygulama seviyesi bağ)" .-> B
    CRED -. "id = user_id" .-> U
    B -. "business_id" .-> MI
```

**Neden ayrık sayaç tabloları?** `businesses` ve `business_stats` 1:1'dir.
Oynak sayaçlar (ortalama, yorum sayısı, tıklama) ayrı tabloda tutulur — profil
satırı sık güncellenmez, cache'i boşuna düşmez.

16 migration dosyası, `-- migrate:up` / `-- migrate:down` blokları ile
(**dbmate** formatı; ORM yok, tüm sorgular ham SQL + `asyncpg`).

---

## Redis: iki ayrı rol

Tek Redis ikisini de yapabilir ama **eviction politikaları çakışır**. Bu yüzden
ayrıldı:

```mermaid
graph TB
    subgraph CACHE["Redis CACHE :6379"]
        C1["maxmemory-policy: allkeys-lru"]
        C2["Yer dolunca ESKİYİ ATAR"]
        C3["Kaybolursa: veri DB'den yeniden okunur"]
        C4["İçerik: geo listeleri, menü, curated raflar"]
    end
    subgraph QUEUE["Redis QUEUE :6380"]
        Q1["maxmemory-policy: noeviction"]
        Q2["AOF açık — kalıcı"]
        Q3["Kaybolursa: İŞ KAYBOLUR"]
        Q4["İçerik: stream:mail · star · price · comment"]
    end

    style CACHE fill:#457b9d,color:#fff
    style QUEUE fill:#7f4f24,color:#fff
```

Tek instance kullanılsaydı cache baskısı kuyruktaki işleri sildirebilirdi —
kullanıcı doğrulama kodunu hiç alamazdı.

### İş türü başına ayrı stream

Her worker **yalnızca kendi** stream'ini okur. Rating Worker `stream:mail`'i asla görmez.

```mermaid
graph LR
    AUTH["Auth"] -->|mail.verification<br/>mail.welcome| SM["stream:mail"]
    USER["User"] -->|mail.welcome| SM
    BIZ["Business"] -->|star.created| SS["stream:star"]
    BIZ -->|comment.created| SC["stream:comment"]
    MENU["Menu"] -->|star.created| SS
    MENU -->|price_perf.created| SP["stream:price"]
    MENU -->|comment.created| SC

    SM -->|cg-mail| MW["Mail Worker"]
    SS -->|cg-rating| RW["Rating Worker"]
    SP -->|cg-rating| RW
    SC -->|cg-nlp| NW["NLP Worker"]
```

Consumer Group sayesinde aynı türden işi birden çok worker replikası **paylaşarak**
işler; başka türden işi almaz.

---

## Event akışı: bir yıldız verildiğinde ne olur?

v1'de bu iş **5 dakikada bir tüm koleksiyonu tarayan cronjob** ile yapılıyordu.
v2'de event-driven: sonuç saniyeler içinde hazır, gereksiz tarama yok.

```mermaid
sequenceDiagram
    participant M as 📱 Mobil
    participant G as Gateway
    participant Menu as Menu Service
    participant DB as menu_db
    participant Q as Redis QUEUE
    participant RW as Rating Worker
    participant Cache as Redis CACHE

    M->>G: POST /menu-api/send_star
    G->>Menu: yönlendir
    Menu->>DB: yıldızı UPSERT (kullanıcı başına tek oy)
    Menu->>Q: XADD stream:star {source, target_id}
    Menu-->>M: 200 OK  (hesap BEKLENMEZ)

    Note over Q,RW: milisaniyeler sonra
    Q->>RW: XREADGROUP
    RW->>Menu: POST /menu-api/internal/recompute
    Menu->>DB: AVG(...) → menu_stats güncelle
    Menu->>Cache: ilgili anahtarları sil
    RW->>Q: XACK
```

**Event yalnızca HEDEFİ taşır** (`{source, target_id}`), yıldız değerini değil.
Worker sahibinden tüm oyları okuyup **sıfırdan** hesaplar. Sonuç: aynı event iki
kez işlense de değer bozulmaz (**idempotent**).

---

## DLQ: zehirli mesaj koruması

Kalıcı hata veren bir iş (geçersiz adres, bozuk veri) tekrar denemekle **asla**
düzelmez — ama sonsuza kadar denenirse kuyruğu zehirler ve gerçek hataları loglarda boğar.

```mermaid
graph TB
    A["İş işlenir"] --> B{Başarılı mı?}
    B -->|evet| C["XACK → kuyruktan düşer"]
    B -->|hayır| D{"Kaç kez denendi?<br/>(XPENDING · times_delivered)"}
    D -->|"< 5"| E["ACK ETME<br/>pending kalır → 60 sn sonra XAUTOCLAIM"]
    E --> A
    D -->|"= 5"| F["stream:*:dlq'ya taşı<br/>+ XACK + log.error"]
    F --> G["İnceleme:<br/>python -m scripts.dlq"]

    style F fill:#b9770e,color:#fff
    style C fill:#1e8449,color:#fff
```

**Sayaç bizim kodumuzda değil.** Redis her consumer group için PEL (Pending
Entries List) tutar; mesaj her teslim edildiğinde sayaç artar. Worker yeniden
başlasa, replika değişse bile sayaç doğru kalır.

DLQ'ya taşınan iş **silinmez**, kenara alınır: orijinal alanların yanına
`dlq_hata`, `dlq_deneme`, `dlq_zaman` yazılır. Sebebi düzeltilip yeniden işlenebilir.

---

## Kimlik doğrulama

JWT: kısa ömürlü `access_token` (15 dk) + uzun ömürlü `refresh_token` (30 gün).
Refresh token'ın **hash'i** veritabanında tutulur, düz metni asla saklanmaz.

### Rotation ve çalıntı tespiti

```mermaid
sequenceDiagram
    participant App as 📱 Uygulama
    participant Auth as Auth Service
    participant DB as auth_db

    App->>Auth: POST /auth/refresh (token A)
    Auth->>DB: token A geçerli mi?
    DB-->>Auth: evet
    Auth->>DB: A'yı "harcandı" işaretle + B'yi kaydet
    Auth-->>App: yeni access + refresh token B

    Note over App,Auth: 🕵️ Hırsız A'nın kopyasıyla gelirse
    App->>Auth: POST /auth/refresh (token A — harcanmış!)
    Auth->>DB: A bulundu ama revoked = true
    Note right of Auth: Aynı token'ın İKİ sahibi var
    Auth->>DB: kullanıcının TÜM oturumlarını sil
    Auth-->>App: 401 — herkes çıkar
```

Meşru kullanıcı şifresiyle geri girer, hırsız giremez.

**İnce ayrım:** `logout` satırı **siler**, rotation **işaretler**. Aksi halde
normal çıkış yapan kullanıcının eski token'ı tekrar gelince sistem bunu hırsızlık
sanıp diğer cihazını da düşürürdü.

---

## Güvenlik katmanları

```mermaid
graph LR
    A["🌐 Dış dünya"] -->|1| B["Gateway<br/>/*/internal/* → 404<br/>varsayılan kapalı"]
    B -->|2| C["JWT<br/>Authorization: Bearer"]
    C -->|3| D["X-Internal-Token<br/>servisler-arası sır"]
    D -->|4| E["Postgres GRANT<br/>chatbot_ro: yalnızca SELECT"]
    E --> F["🗄️ Veri"]
```

1. **Gateway** — tek regex tüm `internal` uçlarını dışarıya kapatır; tanımsız her yol 404.
2. **JWT** — her korumalı uçta kimlik; işlem yapan `sub` ile hedef eşleşmezse 403.
3. **Internal token** — worker'ların çağırdığı uçlarda JWT olamaz (worker'ın hesabı yok);
   paylaşılan sır kullanılır, karşılaştırma `compare_digest` ile (timing attack).
   Sır tanımlı değilse uçlar **açılmaz**, 503 döner (fail-closed).
4. **Veritabanı yetkisi** — chatbot `chatbot_ro` kullanıcısıyla bağlanır;
   `INSERT/UPDATE/DELETE` yetkisi **yoktur**. Kod hatası bile veriyi bozamaz.

Ayrıca: şifreler `bcrypt`, doğrulama kodu DB'de **SHA-256 hash** olarak,
3 yanlış denemede kod geçersiz, sırlar repoda değil env/K8s Secret'ta.

---

## Chatbot mimarisi

LangGraph tabanlı agent. Kendi veritabanı yoktur; `menu_db` ve `business_db`'yi
**salt okunur** okur.

```mermaid
graph LR
    S(["Soru"]) --> RAG["rag_check<br/>Chroma'dan ilgili belgeler"]
    RAG --> MODEL["model<br/>gpt-4o-mini + 30 tool"]
    MODEL -->|tool istedi| TOOLS["tools<br/>SQL çalıştır"]
    TOOLS --> MODEL
    MODEL -->|tool istemedi| RESP["response_generator<br/>doğal Türkçe"]
    RESP --> E(["Cevap: metin + kart verisi"])

    style MODEL fill:#2d6a4f,color:#fff
```

**RAG dallanma yerine bağlam olarak veriliyor.** v1'de bir eşik (0.55) soruyu ya
RAG'e ya tool'lara yönlendiriyordu. Ölçtük, eşik güvenilir ayırmıyor:

| Soru | Doğru belgenin skoru | Sonuç |
|---|---|---|
| "projeyi kimler geliştirdi" | 0.428 | eşiğin altında → **kaçıyordu** |
| "en ucuz yemek hangisi" | 0.483 *(alakasız belge)* | eşik düşürülse **yanlış yakalanırdı** |

Tek bir sayı bu ikisini ayıramaz. Çözüm: belgeler modele **bağlam** olarak
verilir, kararı model verir — uygulama sorusunu bağlamdan cevaplar, veri
sorusunda tool çağırır.

**30 tool**, üç grupta: yemek (14) · işletme (12) · konum (4).
v1'de 49 tool vardı; varyantlar (`_by_business`, `_by_category`) parametreye
çevrildi — aynı yetenekler, daha küçük prompt.

v2'ye özel yeni tool'lar:
- `get_nearby_businesses` — PostGIS ile "yakınımdaki en iyi dönerci"
- `get_business_labels` — NLP'nin ürettiği etiketler ilk kez kullanılıyor: *"bu yerin hijyeni nasıl?"*
- `get_businesses_by_category` — **iki veritabanını birleştiren tek akış**
  (kategori menüde, işletme başka DB'de)

Ses desteği: `/chatbot/transcribe` (Whisper) — mikrofonla soru sorma.

---

## Yapay zekâ servisleri

| Model | Nerede | Ne yapar |
|---|---|---|
| **Türkçe BERT** (`dbmdz/bert-base-turkish-cased`) | NLP Service | Yorumdan 8 etiket: hijyen, kurye, kötü lezzet, porsiyon, eksik ürün, fiyat problemi, genel olumlu, belirsiz. Eşik 0.5 |
| **YOLO** | Food Classification | Yemek fotoğrafından kategori önerisi (`conf > 0.5`) |
| **gpt-4o-mini + Chroma** | Chatbot | Agent + RAG |

Model ağırlıkları (473 MB) **repoda değildir**; imaj derlenirken eklenir.

---

## Kurulum

### Gereksinimler
Docker Desktop · Python 3.12 · (opsiyonel) OpenAI anahtarı

### 1. Ortam değişkenleri
```bash
cp .env.example .env
# .env içindeki JWT_SECRET, SMTP_*, INTERNAL_TOKEN, OPENAI_API_KEY doldurulur
```

### 2. Altyapı
```bash
docker compose up -d          # postgres + 2 redis + gateway
```
İlk açılışta `auth_db`, `user_db`, `business_db`, `menu_db` ve salt okunur
`chatbot_ro` kullanıcısı otomatik oluşur.

### 3. Servisler
```bash
pip install -r requirements.txt -r services/auth/requirements.txt   # her servis için
python -m uvicorn services.auth.main:app --port 8001 --reload
# ... diğer servisler 8002–8008
python -m workers.rating_worker.worker
```

### 4. Chatbot vektör veritabanı (bir kez)
```bash
python -m services.chatbot.rag.build
```

### 5. Doğrulama
```bash
curl http://localhost:8080/geo/cities        # 200 → 81 il
python -m scripts.dlq                        # kuyruklarda birikmiş iş var mı
```

Tüm istekler **`http://localhost:8080`** üzerinden gider.

---

## Testler

```bash
pip install -r requirements-dev.txt
python -m pytest
```

**94 test.** Gerçek şema üzerinde, ayrı `*_test_db` veritabanlarında çalışır —
geliştirme verisine dokunmaz (DSN'in `_test_db` ile bittiğini doğrulayan bir
güvenlik kilidi vardır).

| Dosya | Kapsam |
|---|---|
| `test_auth_flow.py` | kayıt, doğrulama kodu, login, e-posta sahiplenme |
| `test_refresh_rotation.py` | rotation, çalıntı tespiti, logout-all |
| `test_business_authz.py` | 401/403 sınırları |
| `test_internal_token.py` | internal uçların korunması |
| `test_rating_idempotency.py` | aynı event iki kez → değer bozulmuyor |
| `test_dlq.py` | retry, DLQ'ya taşıma (gerçek Redis'e karşı) |
| `test_chatbot_tools.py` · `test_chatbot_api.py` | 30 tool, uç sözleşmesi (OpenAI'siz) |

---

## Klasör yapısı

```
├── gateway/            nginx.conf — tek giriş noktası
├── services/
│   ├── auth/           JWT, e-posta doğrulama
│   ├── user/           profil
│   ├── business/       CRUD + PostGIS + geo
│   ├── menu/           yemek + fiyat/performans
│   ├── media/          GCS
│   ├── nlp/            Türkçe BERT
│   ├── yolo_food_classification/
│   └── chatbot/        LangGraph + RAG + 30 tool
│       ├── tools/      food · business · geo
│       ├── rag/        belgeler + Chroma kurulumu
│       └── repository/ salt okunur SQL
├── workers/            rating · nlp · mail
├── shared/             config · db · jwt · cache · event_bus · consumer
├── deploy/docker/      postgres init betikleri
├── scripts/dlq.py      DLQ inceleme aracı
└── tests/              94 test
```

Her servisin kendi `requirements.txt` ve `Dockerfile`'ı vardır — NLP'nin torch'u
gateway'in imajına bulaşmaz.

Her serviste katmanlar: `router → deps(JWT) → service → repository(ham SQL) → PostgreSQL`

---

## Teknoloji yığını

| Katman | Seçim |
|---|---|
| Dil / framework | Python 3.12 · FastAPI · Uvicorn |
| Veritabanı | PostgreSQL 16 + PostGIS · `asyncpg` · **ham SQL (ORM yok)** |
| Migration | Versiyonlu `.sql` (dbmate formatı) |
| Cache & kuyruk | Redis 7 — **iki ayrı rol** · Redis Streams + Consumer Group |
| Kimlik | JWT (`python-jose`) · `bcrypt` |
| E-posta | `smtplib` (Mail Worker üzerinden asenkron) |
| Nesne depolama | Google Cloud Storage |
| AI | PyTorch · HuggingFace Transformers · Ultralytics YOLO · LangGraph · Chroma · OpenAI |
| Gateway | NGINX |
| Container | Docker (servis başına ayrı imaj, multi-stage, non-root) |
| Hedef ortam | Google Kubernetes Engine |

---

## v1 → v2 neler değişti?

| Konu | v1 | v2 |
|---|---|---|
| Veritabanı | Firebase Firestore | PostgreSQL, database-per-service |
| Kimlik | Firebase Auth | JWT + rotation |
| Zamanlı işler | 2 cronjob, **5 dakikada bir tüm koleksiyonu tara** | Redis Streams, event-driven |
| Cache | yok | Redis (cache-aside + event invalidation) |
| Konum | yalnızca il (plaka) | PostGIS — yakınlık sorguları, mesafe |
| Mimari | 7 FastAPI + **ortak** Firestore | 8 servis + gateway + 3 worker, bağımsız DB |
| Adresler | kod içinde sabit IP | K8s Service DNS + env |
