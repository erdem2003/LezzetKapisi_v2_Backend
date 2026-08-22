# Lezzet Kapısı v2 — Mikroservis Mimari Şeması

> Bu dosya v2'nin genel mikroservis mimarisini, veri akışını ve event (Redis kuyruğu) akışını gösterir.
> Backend detayları için `[[backend]]`, veri modeli için `veri_modeli.md`.

---

## 1. Genel Mimari (High-Level)

```mermaid
flowchart TB
    subgraph Client["📱 İstemci"]
        MOB["Android App<br/>(Jetpack Compose + Retrofit)"]
    end

    subgraph GKE["☁️ Google Kubernetes Engine (GKE)"]
        direction TB
        ING["Ingress"]
        GW["API Gateway<br/>routing + JWT doğrulama + rate-limit"]

        subgraph Sync["Senkron Servisler (FastAPI · asyncpg/ham SQL)"]
            AUTH["Auth Service<br/>JWT / kayıt / e-posta doğrulama"]
            USER["User Service"]
            BIZ["Business Service<br/>işletme + yorum + yıldız + istatistik"]
            MENU["Menu Service<br/>menü + yorum + yıldız + F/P"]
            MEDIA["Media Service<br/>foto → GCS"]
            NOTIF["Notification Service<br/>mail (SMTP)"]
            FOOD["Food Classification<br/>YOLO"]
            CHAT["Chatbot Service<br/>LangGraph + RAG"]
        end

        subgraph Workers["Asenkron Worker'lar (her biri KENDİ stream'i)"]
            RATE["Rating Worker<br/>stream:star · stream:price"]
            NLPW["NLP Worker<br/>stream:comment · BERT"]
            MAILW["Mail Worker<br/>stream:mail · smtplib"]
        end

        subgraph Data["Veri Katmanı"]
            PG[("PostgreSQL<br/>service-per-DB")]
            RCACHE[("Cache Redis<br/>allkeys-lru")]
            RQUEUE[("Queue Redis<br/>noeviction · Streams")]
            CHROMA[("Chroma<br/>vektör DB")]
        end
    end

    subgraph GCP["Google Cloud"]
        GCS[("Google Cloud Storage<br/>profil & yemek fotoları")]
        OPENAI["OpenAI API<br/>(chatbot + whisper)"]
    end

    MOB -->|HTTPS| ING --> GW
    GW --> AUTH & USER & BIZ & MENU & MEDIA & NOTIF & FOOD & CHAT

    AUTH --- PG
    USER --- PG
    BIZ --- PG
    MENU --- PG
    MEDIA --> GCS

    AUTH -->|stream:mail| RQUEUE
    BIZ -->|stream:star / stream:comment| RQUEUE
    MENU -->|stream:price / stream:comment| RQUEUE
    RQUEUE -->|consume| RATE
    RQUEUE -->|consume| NLPW
    RQUEUE -->|consume| MAILW

    RATE -->|hesap yaz| PG
    NLPW -->|etiket yaz| PG
    RATE -->|invalidate| RCACHE
    NLPW -->|invalidate| RCACHE

    BIZ <-->|cache-aside| RCACHE
    MENU <-->|cache-aside| RCACHE
    USER <-->|cache-aside| RCACHE

    CHAT --- CHROMA
    CHAT -->|read-model sorgu| PG
    CHAT --> OPENAI
```

---

## 2. Event / Redis Kuyruğu Akışı (Cronjob'un yerini alan yapı)

```mermaid
sequenceDiagram
    participant U as 📱 Kullanıcı
    participant GW as API Gateway
    participant BIZ as Business/Menu Service
    participant PG as PostgreSQL
    participant Q as Redis Queue/Streams
    participant RATE as Rating Worker
    participant NLP as NLP Worker
    participant C as Redis Cache

    Note over U,C: YILDIZ VERME AKIŞI (event-driven)
    U->>GW: POST /send_star (JWT)
    GW->>BIZ: doğrulanmış istek (X-User-Id)
    BIZ->>PG: yıldızı upsert et
    BIZ->>Q: publish "star.created"
    BIZ-->>U: 200 OK (anında)
    Q->>RATE: consume "star.created"
    RATE->>PG: average_star / count / total yeniden hesapla
    RATE->>C: business:{id} cache invalidate

    Note over U,C: YORUM AKIŞI (event-driven)
    U->>GW: POST /send_comment (JWT)
    GW->>BIZ: doğrulanmış istek
    BIZ->>PG: yorumu kaydet (classified=false)
    BIZ->>Q: publish "comment.created"
    BIZ-->>U: 200 OK
    Q->>NLP: consume "comment.created"
    NLP->>NLP: BERT ile 8 etiketi hesapla
    NLP->>PG: yorum etiketlerini + işletme labels[] güncelle
    NLP->>C: ilgili cache invalidate
```

**v1 farkı:** v1'de `Business_Cronjob`/`Menu_Cronjob` her **5 dakikada bir** `classified=False` / `calculate=False` kayıtları tarıyordu (polling). v2'de işlem **olay anında** kuyruğa düşer ve worker tüketir → gecikme yok, gereksiz tarama yok, bağımsız ölçeklenir (HPA + kuyruk derinliği).

---

## 3. Servis ↔ Veritabanı Eşlemesi (Database-per-Service)

```mermaid
flowchart LR
    AUTH["Auth Service"] --> AUTHDB[("auth_db<br/>credentials, refresh_tokens")]
    USER["User Service"] --> USERDB[("user_db<br/>users")]
    BIZ["Business Service"] --> BIZDB[("business_db<br/>businesses, business_comments, business_stars")]
    MENU["Menu Service"] --> MENUDB[("menu_db<br/>menu_items, menu_comments, menu_stars, price_performance, food_categories")]
    MEDIA["Media Service"] --> GCSB[("GCS bucket")]
    NOTIF["Notification Service"] --> NDB[("notification_db<br/>mail log — opsiyonel")]
    CHAT["Chatbot"] --> CH[("Chroma vektör")]
```

> Her servis **yalnızca kendi DB'sine** yazar/okur (erişim `asyncpg` + **ham SQL**, ORM yok). Başka servisin verisine ihtiyaç olduğunda HTTP (senkron) veya event (asenkron) kullanılır — doğrudan cross-DB sorgu **yasak**.

### 3.1 Redis Topolojisi (2 ayrı instance)

```mermaid
flowchart LR
    subgraph R1["Cache Redis"]
        C1["maxmemory-policy:<br/>allkeys-lru"]
    end
    subgraph R2["Queue Redis"]
        C2["maxmemory-policy:<br/>noeviction + AOF"]
    end
    SVC["Servisler"] <-->|cache-aside| R1
    SVC -->|XADD stream:*| R2
    R2 -->|XREADGROUP| WK["Worker'lar"]
```

> **Neden 2 ayrı?** Cache eviction'ı (`allkeys-lru`) kuyruk verisini silebilir; kuyruk ise `noeviction` ister. Farklı amaç + çakışan config → **ayrı instance**. **Replica** bundan farklı bir konudur (HA/failover için her instance'a ayrıca eklenir; prod'da Memorystore HA tier otomatik sağlar).

---

## 4. Servis Portları / Path'leri (Ingress Routing)

| Path (Gateway) | Servis | Not |
|----------------|--------|-----|
| `/auth/*` | Auth Service | register, login, refresh |
| `/user-api/*` | User Service | profil |
| `/business-api/*` | Business Service | yorum, yıldız, işletme detay/istatistik, `nearby` (PostGIS) |
| `/geo/*` | Business Service | `cities` (81 il) + `districts` (il→ilçe cascading), read-only cache |
| `/menu-api/*` | Menu Service | menü, yorum, yıldız, fiyat/performans |
| `/media/*` | Media Service | upload/delete → GCS |
| `/notification/*` | Notification Service | mail şablon/gönderim API (asıl gönderim Mail Worker) |
| `/food-classification/*` | Food Classification | YOLO |
| `/chatbot/*` | Chatbot Service | send_prompt, transcribe |

### 4.1 Event Kanalları (Stream ↔ Worker izolasyonu)

| Stream (kanal) | Yayınlayan | Tüketen worker | Consumer group |
|----------------|-----------|----------------|----------------|
| `stream:star` | Business Service | Rating Worker | `cg-rating` |
| `stream:price` | Menu Service | Rating Worker | `cg-rating` |
| `stream:comment` | Business / Menu Service | NLP Worker | `cg-nlp` |
| `stream:mail` | Auth Service | Mail Worker | `cg-mail` |

> Her worker yalnızca kendi stream'ini `XREADGROUP` ile okur → **iş türleri karışmaz**. Aynı stream'e birden çok worker replikası eklenirse (aynı consumer group) yük paylaşılır; farklı türden iş **alınmaz**.

---

## 5. Ölçekleme & Dağıtım Notları

- Her servis + worker → ayrı **Deployment/Service**; stateless servisler HPA ile CPU'ya, worker'lar kuyruk derinliğine göre ölçeklenir.
- **Cloud SQL (PostgreSQL)** + **Memorystore (Redis) × 2** (Cache + Queue, ayrı instance; prod'da HA tier ile otomatik replica) önerilir.
- AI pod'ları (NLP/YOLO) ağır → ayrı node-pool / resource limitleri.
- Gizli bilgiler **Kubernetes Secret**, GCS erişimi **Workload Identity**.

---

## 6. İlgili Dosyalar
- `[[backend]]` · `[[mobil]]` · `veri_modeli.md` · `legacy_analiz.md` · `RAKIP_ANALIZI.md` · `rule.md`
