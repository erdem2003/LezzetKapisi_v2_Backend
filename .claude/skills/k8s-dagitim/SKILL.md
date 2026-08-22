---
name: k8s-dagitim
description: Lezzet Kapısı v2'yi host'ta uvicorn ile çalışan hâlden GKE'de çalışan hâle taşıma sırası — F2 (servisleri docker-compose'a alma, nginx upstream ve DSN dönüşümü) → F3 (dbmate'i akışa bağlama) → imaj derleme doğrulaması → deploy/k8s manifest seti (Deployment, ClusterIP Service, Ingress, ConfigMap, Secret, HPA, probe) → GKE. "Compose'a al", "docker build", "imajı derle", "k8s manifest yaz", "deployment", "ingress", "secret", "configmap", "HPA", "GKE'ye çıkalım", "F2", "Faz 6", "CI kuralım" gibi her istekte MUTLAKA bu skill'i kullan. Tek kapı gateway ilkesi, iki Redis ayrımı ve sır yönetimi burada denetlenir.
---

# Dağıtım Dilimi — Host'tan GKE'ye

Bu depoda dağıtım bir "son adım" değil, **kritik yolun kendisi**:

```
#F1 (compose) → #F2 (dbmate) → #F4 (log/request-id) → #F5 (doküman) → #F6 (GKE)

(eski adlarıyla: F2 → F3 → G1 → G2 → Faz 6. Tam liste: ../LezzetKapisiv2Hafiza/RAKIP_ANALIZI.md Faz 0)
```

Sıra atlanmaz. F2 bitmeden manifest yazmak, çalıştığı hiç görülmemiş bir şeyi
Kubernetes'e taşımaktır.

---

## 0. Nerede olduğunu doğrula (her seferinde)

```bash
docker compose ps                      # hangi konteynerler ayakta
curl -s localhost:8080/gateway/health  # gateway cevap veriyor mu
grep -n "upstream" gateway/nginx.conf  # host.docker.internal mi, servis adi mi
```

Bugünkü başlangıç noktası: compose'da **yalnız altyapı** var
(postgres 5433 · redis-cache 6379 · redis-queue 6380 · gateway 8080), servisler host'ta
uvicorn ile çalışıyor. `services/chatbot` için Dockerfile **yok**. NLP ve YOLO imajları
**hiç derlenmedi**.

⚠️ `kavramla` projesi 5433 ve 6379'u tutuyor olabilir — başlamadan onu durdur.

---

## 1. F2 — Servisleri compose'a al

**Sıra: bir servis, doğrula, sonraki.** On servisi birden yazıp sonunda hata avlamak
bu depoda bir kez pahalıya patladı.

### (a) Eksik Dockerfile'ı tamamla

`services/chatbot/Dockerfile` — mevcut 11 Dockerfile'ın deseninde: multi-stage, non-root,
`requirements.txt` servise özel. Chatbot `chroma/` dizinine ihtiyaç duyar; imaja gömülecek mi
kalıcı birimden mi geleceği **bilinçli** seçilir ve yorumda yazılır.

### (b) Compose girdisi

```yaml
  auth:
    build: { context: ., dockerfile: services/auth/Dockerfile }
    env_file: .env
    depends_on: [postgres, redis-cache, redis-queue]
    restart: unless-stopped
    # ports: YOK — tek kapi gateway (8080)
```

- **`ports:` yazma.** Dışarı açılan tek port gateway'in 8080'i.
- Worker'lar aynı desende, `depends_on: [redis-queue]`.
- `healthcheck`: servisler `/health` ve `/ready` sunuyor.

### (c) Adres dönüşümleri

| Nereden | Nereye |
|---------|--------|
| `.env` `postgresql://...@localhost:5433/...` | `@postgres:5432/...` |
| `.env` `redis://localhost:6379` | `redis://redis-cache:6379` |
| `.env` `redis://localhost:6380` | `redis://redis-queue:6379` |
| `nginx.conf` `server host.docker.internal:8001` | `server auth:8000` (hepsi 8000) |
| compose `extra_hosts: host.docker.internal` | artık gereksiz, kaldır |

**`.env.example`'ı da güncelle.** Şu an 3 anahtar bunu atlamış; başka makinede servis açılmıyor.

### (d) Doğrulama

```bash
docker compose build auth && docker compose up -d auth
docker compose logs --tail=30 auth
curl -s localhost:8080/auth/... -o /dev/null -w "%{http_code}\n"
```

Konteynerleştirme bu depoda **3 gizli hata** yakaladı (auth'ta `redis`, menu'de `httpx`
eksikti; worker'lar için `shared/internal_token.py` ayrıldı). Derlemeden bilinemez.

---

## 2. F3 — dbmate'i akışa bağla

16 migration zaten dbmate formatında ve dört DB'de `schema_migrations` dolu.
Kalan iş **PATH/compose bağlaması**: migration'ı çalıştıran adım compose'da ya da
bir `init` job'unda tanımlı olmalı.

- Servis başlangıcında migration çalıştırma; ayrı adım olsun (paralel replikada yarış olur).
- K8s'te bu bir **Job** ya da `initContainer` olur; hangisini seçtiğini yorumda yaz.

---

## 3. İmaj derleme doğrulaması

**Hepsini derle, özellikle hiç derlenmemiş ikisini:**

```bash
docker build -f services/nlp/Dockerfile -t lk-nlp .
docker build -f services/yolo_food_classification/Dockerfile -t lk-yolo .
```

- NLP imajı torch CPU indeksini kullanıyor ve HF modelini **build sırasında** indirip
  `HF_HUB_OFFLINE=1` yapıyor — bu adım internet ister, derleme uzun sürer, boyutu ölç ve yaz.
- İmaj boyutlarını tablo hâlinde raporla. AI imajları büyük olacak; bu Faz 6'daki
  node-pool kararının girdisidir.

---

## 4. K8s manifest seti (`deploy/k8s/`)

Klasör bugün **yok**; sıfırdan kurulacak. Önerilen düzen:

```
deploy/k8s/
  00-namespace.yaml
  10-configmap.yaml        servis adresleri, TTL'ler, bucket adi  (SIR YOK)
  11-secret.example.yaml   anahtar ADLARI + bos degerler; gercek deger repoya girmez
  20-postgres.yaml         (ya da Cloud SQL + Auth Proxy sidecar notu)
  21-redis-cache.yaml      allkeys-lru, volume YOK
  22-redis-queue.yaml      noeviction + AOF, kalici volume
  30-<servis>.yaml         Deployment + ClusterIP Service  (x8)
  40-<worker>.yaml         Deployment  (x3, Service yok)
  50-ingress.yaml          path yonlendirme
  60-hpa.yaml              kuyruk derinligine gore worker olcekleme
```

**Her manifest için kontrol listesi:**

- [ ] `resources.requests/limits` yazıldı (AI pod'ları için bol).
- [ ] `livenessProbe`/`readinessProbe` → `/health` ve `/ready`. **Worker'da HTTP probe yok**
      (port dinlemiyor) — `exec` ya da süreç bazlı.
- [ ] Sır `Secret`'tan, yapılandırma `ConfigMap`'ten. `JWT_SECRET`, `INTERNAL_TOKEN`,
      `SMTP_*`, `OPENAI_API_KEY` **asla** ConfigMap'e girmez.
- [ ] GCS erişimi **Workload Identity** ile; GCP anahtar JSON'u imaja/Secret'a gömülmez.
- [ ] Servis adresleri env'den ve **Service DNS adıyla** (`http://nlp:8000`) — hardcoded IP yok.
- [ ] Ingress path'leri gateway ile birebir: `/auth` `/user-api` `/business-api` `/geo`
      `/menu-api` `/media` `/food-classification` `/chatbot`. **NLP yok.**
- [ ] Internal uç engellemesi korunuyor: `/<servis>/internal/...` dışarıdan **404**.
- [ ] İki Redis ayrı kalmış (cache `allkeys-lru`, queue `noeviction`+AOF).
- [ ] Worker HPA'sı **`XLEN stream:*`** metriğine bağlı, CPU'ya değil.

---

## 5. CI (GitHub Actions)

94 test var ama kimse çalıştığını görmüyor. En küçük faydalı boru hattı:

1. `push` ve `pull_request` → servisleri ayağa kaldır (postgres + iki redis service container)
   → `python -m pytest` → sonucu rozet olarak `README.md`'ye.
2. Testler yeşilse **imajları derle** — NLP/YOLO'nun derlenmediği gerçeği böylece
   her push'ta kendini gösterir.

---

## 6. Bitirme kontrolü

- [ ] `docker compose up -d` ile **tüm** sistem ayağa kalkıyor; host'ta uvicorn gerekmiyor.
- [ ] Servislerin hiçbiri dışarı port açmıyor; `curl localhost:8002` **bağlanmıyor**,
      `curl localhost:8080/business-api/...` çalışıyor.
- [ ] Internal uç dışarıdan 404, tokensiz servis içinden 403.
- [ ] `python -m pytest` yeşil (sayıyı söyle).
- [ ] Yeni env anahtarı `.env` **ve** `.env.example`'da.
- [ ] Repoda sır yok; `git status` beklenmedik dosya göstermiyor.
- [ ] `hafiza-senkron` ile `RAKIP_ANALIZI.md` güncellendi (F2/F3/Faz 6 durumu).

---

## Sık yapılan hatalar

| Hata | Belirti | Çare |
|------|---------|------|
| Compose'da servise `ports:` yazmak | Servis gateway'i atlayarak dışarı açılır | Tek kapı 8080 |
| nginx upstream'ini 800X'te bırakmak | 502 Bad Gateway | `server auth:8000` |
| `.env.example`'ı unutmak | Başka makinede servis açılmaz | İkisini birlikte düzenle |
| Tek Redis'e indirmek | Yoğunlukta kuyruk mesajı kaybolur | `noeviction` ayrı kalır |
| Sırrı ConfigMap'e koymak | Şifrelenmez | `Secret` |
| GCP JSON'unu imaja kopyalamak | Kural ihlali + sızıntı riski | Workload Identity |
| Worker'a HTTP probe | Sürekli restart | `exec` probe |
| Worker HPA'sını CPU'ya bağlamak | Kuyruk şişerken ölçeklenmez | `XLEN stream:*` |
| Migration'ı servis başlangıcına koymak | Replikalar yarışır | Ayrı Job / initContainer |
| Derlemeden "imaj hazır" demek | Eksik bağımlılık üretimde patlar | `docker build` çalıştır |
