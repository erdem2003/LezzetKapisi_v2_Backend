# Lezzet Kapısı v2 — Backend

[![CI](https://github.com/erdem2003/LezzetKapisi_v2_Backend/actions/workflows/ci.yml/badge.svg)](https://github.com/erdem2003/LezzetKapisi_v2_Backend/actions/workflows/ci.yml)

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
    CHAT -.internal HTTP.-> BIZ & MENU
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
| **Auth** | 8001 | 9 | Kayıt, e-posta doğrulama, JWT üret/yenile/iptal, **hesap silme (KVKK)** | `auth_db` |
| **Business** | 8002 | 28 | İşletme CRUD, yıldız, yorum, **PostGIS yakınlık**, il/ilçe, **zengin profil · yorum oyu · moderasyon · panel · yerinde-yazıldı rozeti** | `business_db` |
| **Media** | 8003 | 2 | Foto yükleme → GCS, eski fotoyu silme, **sahibine göre toplu silme** | — |
| **Food Classification** | 8004 | 1 | YOLO ile fotoğraftan yemek kategorisi | — |
| **Menu** | 8005 | 26 | Yemek CRUD, yıldız, **fiyat/performans**, yorum, **zam takibi · fiyat endeksi · haftalık F/P şampiyonları · fotoğrafla arama** | `menu_db` |
| **User** | 8006 | 9 | Kullanıcı profili, **favoriler** | `user_db` |
| **NLP** | 8007 | 1 | Türkçe BERT çok-etiketli yorum sınıflandırma | — |
| **Chatbot** | 8008 | 3 | LangGraph agent + RAG + 33 tool, **yorum özeti üretimi** | *(kendi DB'si yok — business/menu'yü internal HTTP ile okur)* |

<sub>* Geliştirme portları. Konteynerde hepsi **8000** dinler; dışarı açılan tek port gateway'inkidir.</sub>

**Worker'lar** (HTTP sunucusu değil, kuyruktan beslenir):

| Worker | Dinlediği stream | Görevi |
|---|---|---|
| **Rating Worker** | `stream:star` · `stream:price` | Ortalama yıldız ve fiyat/performansı yeniden hesaplatır |
| **NLP Worker** | `stream:comment` | BERT ile 8 etiket çıkarır, `labels` sayaçlarını güncelletir |
| **Mail Worker** | `stream:mail` | Doğrulama kodu ve hoş geldin e-postasını gönderir |
| **Account Worker** | `stream:account_deleted` | Hesap silinince her servisin internal silme ucunu çağırır (KVKK) |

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

35 migration dosyası, `-- migrate:up` / `-- migrate:down` blokları ile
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
    D --> F["🗄️ Veri"]
```

1. **Gateway** — tek regex tüm `internal` uçlarını dışarıya kapatır; tanımsız her yol 404.
2. **JWT** — her korumalı uçta kimlik; işlem yapan `sub` ile hedef eşleşmezse 403.
3. **Internal token** — worker'ların ve chatbot'un çağırdığı uçlarda JWT olamaz (bunların
   kullanıcı hesabı yok); paylaşılan sır kullanılır, karşılaştırma `compare_digest` ile
   (timing attack). Sır tanımlı değilse uçlar **açılmaz**, 503 döner (fail-closed).

Not: chatbot eskiden (`chatbot_ro` rolüyle) business_db/menu_db'ye doğrudan bağlanıp
salt okuyordu — bu, database-per-service kuralının ihlaliydi ve bir mimari denetimde
yakalandı (F3-F4). Artık chatbot'un DB'lere hiçbir bağlantısı yok; veriye yalnızca
business/menu servislerinin internal HTTP uçlarından, yukarıdaki 3. katmandan geçerek
ulaşıyor.

Ayrıca: şifreler `bcrypt`, doğrulama kodu DB'de **SHA-256 hash** olarak,
3 yanlış denemede kod geçersiz, sırlar repoda değil env/K8s Secret'ta.

---

## Chatbot mimarisi

LangGraph tabanlı agent. Kendi veritabanı yoktur; `menu_db` ve `business_db`'ye hiç
bağlanmaz — verilere business/menu servislerinin **internal HTTP uçlarından** ulaşır
(eskiden `chatbot_ro` roluyle DOĞRUDAN SQL okuyordu; bir mimari denetim bunu
database-per-service ihlali olarak işaretledi, F3'te HTTP'ye taşındı, F4'te
`chatbot_ro` rolü veritabanından tamamen kaldırıldı).

```mermaid
graph LR
    S(["Soru"]) --> RAG["rag_check<br/>Chroma'dan ilgili belgeler"]
    RAG --> MODEL["model<br/>gpt-4o-mini + 33 tool"]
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

**33 tool**, üç grupta: yemek · işletme · konum (kişiselleştirme tool’ları #14 ile eklendi).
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
Docker Desktop · (host'ta geliştirme için) Python 3.12 · (opsiyonel) OpenAI anahtarı

### 1. Ortam değişkenleri
```bash
cp .env.example .env
# .env içindeki JWT_SECRET, INTERNAL_TOKEN, SMTP_*, OPENAI_API_KEY doldurulur.
# INTERNAL_TOKEN üretmek için:
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
`.env` **repoya girmez** (`.gitignore`). Üretimde aynı değerler K8s Secret'tan gelir;
kod farkı bilmez (`os.getenv`).

### 2. Yığını ayağa kaldır
```bash
docker compose up -d --build          # ÇEKİRDEK — ~410 MB RAM
```
Bu komut sırasıyla:
1. **postgres** (PostGIS) + **redis-cache** + **redis-queue** açar; ilk açılışta
   `auth_db`, `user_db`, `business_db`, `menu_db` oluşur,
2. **migrate** (dbmate) işini çalıştırıp dört veritabanının şemasını uygular ve çıkar,
3. **çekirdek 5 servis + 5 worker**'ı başlatır (nlp-worker `ai` profilinde),
4. **gateway**'i açar → `http://localhost:8080`.

#### Yapay zekâ servisleri — profille gelir
Ağır servisler (torch taşıyanlar) `profiles:` ile işaretli; yukarıdaki komut onları
**başlatmaz**. Günlük geliştirme ve mobil testin çoğu çekirdekle döner:

```bash
docker compose --profile ai up -d                        # nlp + nlp-worker + food-classification
docker compose --profile chatbot up -d                   # chatbot
docker compose --profile monitoring up -d                # Prometheus + Grafana + kuyruk exporter'ı (#41)
docker compose --profile ai --profile chatbot --profile monitoring up -d   # hepsi
```

| Profil | Neyi çalıştırır | Hangi özellik buna bağlı |
|--------|------------------|--------------------------|
| *(yok)* | gateway · auth · user · business · menu · media · 5 worker | giriş, işletme, menü, yıldız, yorum, favori, panel, hesap silme |
| `ai` | nlp · nlp-worker · food-classification | yorum etiketleri · etiket trendi · fotoğrafla arama · menü kategori önerisi |
| `chatbot` | chatbot | Chef sekmesi · sesli yorum · yorum özeti |
| `monitoring` | prometheus · grafana · queue-exporter | Faz 4 #41 kanıt paneli (istek gecikmesi + kuyruk derinliği), Faz 5 #54'ün ön koşulu |

`monitoring` açıkken: Grafana `http://localhost:3000` (anon salt-okunur) ya da gateway
üzerinden `http://localhost:8080/admin/grafana/`; Prometheus `http://localhost:9090`.
Dashboard ve datasource elle kurulmaz, `monitoring/grafana/provisioning/`'den otomatik
yüklenir.

> **`nlp-worker` neden `ai` profilinde:** çekirdekte kalsaydı NLP servisi kapalıyken yorum
> event'lerini işlemeye çalışır, 5 denemede DLQ'ya atardı — özellik "kapalı" değil **bozuk**
> olurdu. Kapalı bir özellik dürüsttür; sessizce veri kaybeden bir özellik değildir.

Her servisin bir `mem_limit`'i vardır (tavan, rezervasyon değil): kaçan bir süreç makineyi
değil kendini öldürsün.

> ⚠️ **Port çakışması:** `kavramla` projesi 5433 ve 6379 portlarını kullanıyor.
> Önce onun konteynerlerini durdur: `docker stop kavramla_*`

**Uygulama servislerinde `ports:` yoktur** — dışarıya açılan tek kapı gateway'dir.
`curl http://localhost:8001/health` **çalışmaz**; bu kasıtlıdır (internal uçlar
host'tan da erişilemez → gateway regex'i ve internal token'ın üstüne üçüncü katman).

### 3. Doğrulama
```bash
docker compose ps                              # hepsi Up / healthy
curl http://localhost:8080/gateway/health      # {"status":"ok"}
curl -i http://localhost:8080/business-api/internal/business-ids   # 404 (kapalı olmalı)
curl -i http://localhost:8001/health           # bağlanamamalı (port yayınlanmıyor)
python -m scripts.dlq                          # kuyruklarda birikmiş iş var mı
```

### 4. Chatbot vektör veritabanı (bir kez)
```bash
python -m services.chatbot.rag.build           # ./services/chatbot/chroma üretir
docker compose restart chatbot                 # klasör konteynere mount edilidir
```

### Host'ta geliştirme (compose olmadan)
Kodda değişiklik yaparken yeniden imaj derlemek yerine servisi doğrudan çalıştırmak
daha hızlı. Altyapıyı konteynerde bırakıp servisi host'ta aç:
```bash
docker compose up -d postgres redis-cache redis-queue
pip install -r requirements.txt -r services/business/requirements.txt
python -m uvicorn services.business.main:app --port 8002 --reload
python -m workers.rating_worker.worker
```
`.env` bu durum için `localhost` adreslerini taşır; compose çalışırken bu değerler
`docker-compose.yaml`'daki `environment:` bloğuyla servis adlarına çevrilir
(`postgres:5432`, `http://business:8000`). **Hardcoded IP hiçbir yerde yok.**

### Migration (dbmate)
Şema, servis kodunun değil ayrı bir adımın işidir; `docker compose up` bunu otomatik
çalıştırır. Elle:
```bash
docker compose run --rm migrate
```
İdempotenttir: uygulanmış migration'ları `schema_migrations` tablosundan görür ve atlar.
Yeni migration eklemek = `services/<servis>/migrations/` altına
`YYYYMMDDHHMMSS_ad.sql` dosyası koymak (`-- migrate:up` / `-- migrate:down` blokları).

### API dokümanı (OpenAPI)
Her servis kendi şemasını üretir. Tümünü dosyaya dökmek için:
```bash
python -m scripts.openapi           # docs/openapi/<servis>.json
```
Servis ayaktayken tarayıcıdan: `http://localhost:8080/...` üzerinden **açılmaz**
(gateway `/docs` yollarını dışarı vermez). Geliştirmede host'ta çalışan servisin
`/docs` adresi kullanılır. Gateway üzerinde tek birleşik Swagger **#43**'te
(`faz4.md`) planlanıyor.

### Dağıtım (GKE)
Kubernetes manifest'leri `deploy/k8s/` altında; adım adım anlatım:
[`deploy/k8s/README.md`](deploy/k8s/README.md).

---

## Testler

```bash
pip install -r requirements-dev.txt
python -m pytest
```

**293 test · %76 kapsam.** Gerçek şema üzerinde, ayrı `*_test_db` veritabanlarında çalışır —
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
| `test_chatbot_tools.py` · `test_chatbot_api.py` | 33 tool, uç sözleşmesi (OpenAI'siz) |
| `test_faz1_guven.py` | zengin profil + `open_now`, yorum oyu, moderasyon, hesap bazlı hız sınırı (429), işletme paneli 403, yerinde-yazıldı rozeti |
| `test_faz2_urun.py` | zam takibi ve fiyat endeksi, F/P şampiyon cache'inin olayla tazelenmesi, favoriler, KVKK silme (503 + idempotentlik + anonimleştirme) |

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
│   └── chatbot/        LangGraph + RAG + 33 tool
│       ├── tools/      food · business · geo
│       ├── rag/        belgeler + Chroma kurulumu
│       └── repository/ salt okunur SQL
├── workers/            rating · nlp · mail · account
├── shared/             config · db · jwt · cache · event_bus · consumer
│                       · ratelimit (#4) · logging_setup (#F4) · kvkk (#18)
├── deploy/
│   ├── docker/         postgres init betikleri
│   └── k8s/            GKE manifest'leri (#F6) — namespace, config, secret şablonu,
│                       veri katmanı, migrate Job, servisler, worker'lar, ingress, HPA
├── scripts/
│   ├── dlq.py          DLQ inceleme aracı
│   └── openapi.py      OpenAPI şemalarını dosyaya döker (#F5)
└── tests/              293 test
```

Her servisin kendi `requirements.txt` ve `Dockerfile`'ı vardır — NLP'nin torch'u
gateway'in imajına bulaşmaz.

Her serviste katmanlar: `router → deps(JWT) → repository(ham SQL) → PostgreSQL`

> Bu satır bir süre araya bir `service` katmanı yazıyordu — **öyle bir katman yok**.
> Router doğrudan repository çağırıyor; iş mantığı ya router'da ya worker'da.
> Ara katman eklemek, tek istemcili bu projede taşınacak bir dosya daha demekti.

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
| Mimari | 7 FastAPI + **ortak** Firestore | 8 servis + gateway + 6 worker, bağımsız DB |
| Adresler | kod içinde sabit IP | K8s Service DNS + env |
