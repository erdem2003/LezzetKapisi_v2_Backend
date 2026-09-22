# Ücretsiz Canlı Ortam — Render + Vercel

Bu belge, Lezzet Kapısı v2'nin ücretsiz bulut dağıtımının ne olduğunu, neyin nerede
durduğunu ve sıfırdan tekrar kurmak gerekirse hangi adımların izleneceğini anlatır.

## Neden bu yerleşim

Render'ın ücretsiz planında **background worker ve private service yoktur**; yalnızca
web service ve static site ücretsizdir. Vercel'de ise uzun ömürlü süreç yoktur. Bu iki
kısıt, mimariyi bozmadan şöyle karşılandı:

| Parça | Nerede | Not |
|---|---|---|
| auth, user, business, menu, media, chatbot | Render free web service (Frankfurt) | Docker runtime, `branch: render` |
| mail, account, rating, push, cekilis worker'ları | İlgili servisin **süreci içinde** | `GOMULU_WORKERLAR` env'i → `shared/embedded_workers.py` |
| nlp, food-classification, nlp-worker | **Canlıda yok** | torch + 423 MB BERT + YOLO, 512 MB'a sığmaz; lokalde `--profile ai` |
| Gateway (tek kapı) | Vercel rewrite'ları (`web/vercel.json`) | nginx'in yerine geçer; uyumaz, TLS ve alan adı hazır |
| PostgreSQL + PostGIS | Render free Postgres | ⚠️ **22.10.2026'da silinir** (free DB 30 gün ömürlü) |
| Redis (cache + kuyruk) | Render Key Value free | 25 MB, `noeviction`, kalıcılık yok |
| Prometheus / Grafana | **Canlıda yok** | Disk + bellek maliyeti; Render'ın kendi log/metrik ekranı kullanılır |

Worker'lar neden gömülü çalışabiliyor: event'i zaten aynı servisin HTTP isteği
üretiyor. Kullanıcı yıldız verdiğinde business servisi zaten uyanık, `stream:star`a
iş bırakılıyor ve aynı süreçteki rating thread'i işi hemen alıyor. Tek istisna
çekiliş zamanlayıcısı: planlanan çekiliş, business bir sonraki uyanışında sonuçlanır.

## Kaynaklar (oluşturulmuş)

- Postgres: `dpg-dapeanajnfac7385tid0-a` — db `lezzet_postgres`, kullanıcı `lezzet_postgres_user`
- Key Value: `red-dape8rqjnfac7385mveg` — `lezzet-redis`
- Workspace: `tea-d37s6v9r0fns738ae1ag` (My Workspace)

Ücretsiz planda tek Postgres **örneği** ve o örnekte tek **veritabanı** var; yeni
veritabanı açılamıyor. Bu yüzden database-per-service kuralı canlıda **şema-per-servis**
olarak uygulanır: `auth`, `user_svc`, `business`, `menu` şemaları. Servisler `DB_SCHEMA`
env'i ile kendi şemalarına bağlanır (`shared/db.py`, `search_path`). Uzantılar
(`postgis`, `pgcrypto`) `public` şemasında tutulur, her servis oradan kullanır.
Compose ve K8s'te hiçbir şey değişmez: orada hâlâ dört ayrı veritabanı vardır.

## Kurulum adımları

### 1. Bağlantı bilgileri
`.env.render` dosyasına (repoya girmez) iki değer:
- `POSTGRES_EXTERNAL_URL` — Render panosu → Postgres → Connections → External Database URL
- `REDIS_INTERNAL_URL` — Render panosu → Key Value → Connections → Internal Key Value URL

### 2. Migration
```
python -m scripts.uzak_migration --dsn "<POSTGRES_EXTERNAL_URL>" --servis auth     --sema auth
python -m scripts.uzak_migration --dsn "<POSTGRES_EXTERNAL_URL>" --servis user     --sema user_svc
python -m scripts.uzak_migration --dsn "<POSTGRES_EXTERNAL_URL>" --servis business --sema business
python -m scripts.uzak_migration --dsn "<POSTGRES_EXTERNAL_URL>" --servis menu     --sema menu
```
Betik dbmate ile uyumludur: `-- migrate:up` bölümünü çalıştırır, `schema_migrations`
tablosuna yazar, ikinci çalıştırmada uygulanmışları atlar.

### 3. Servisler
`render.yaml` blueprint'i altı servisin tamamını tanımlar. Panodan "New Blueprint
Instance" ile kurulursa veritabanı ve Redis bağlantıları otomatik bağlanır
(`fromDatabase` / `fromService`); `sync: false` işaretli sırlar elle girilir:
`JWT_SECRET`, `INTERNAL_TOKEN`, `QR_SIGNING_SECRET`, `SMTP_USER`, `SMTP_PASSWORD`,
`OPENAI_API_KEY`.

Sırlar **canlı için yeniden üretilir**, geliştirme `.env`'indekiler taşınmaz.

Media servisinin GCS anahtarı ve push worker'ın FCM anahtarı Render **Secret File**
olarak yüklenir (`/etc/secrets/gcs-key.json`), env yalnızca yolu gösterir.

### 4. Vercel kapısı
Vercel projesi: repo `erdem2003/LezzetKapisi_v2_Backend`, dal `render`, **Root Directory
= `web`**, framework "Other", build komutu yok. `web/vercel.json` yolları Render
adreslerine yönlendirir ve `/<servis>/internal...` yollarını 404 ile keser.

Mobil uygulamanın `BASE_URL`'i bu Vercel adresidir; Render adresleri doğrudan
kullanılmaz.

## Kabul edilmiş bedeller

- **Soğuk açılış:** 15 dk trafiksizlikten sonra servis uyur, ilk istek ~50 sn sürer ve
  Vercel rewrite'ı 30 sn'de 504 döndürebilir; ikinci istek çalışır.
- **Aylık 750 instance-hour** workspace geneli ortak bütçedir. Servisleri cron ile
  uyanık tutmak bu bütçeyi tek serviste bitirir — bilinçli olarak yapılmıyor.
- **Tek açık kapı zayıfladı:** ücretsiz planda private service yok, altı Render adresi de
  public. İç uçlar `X-Internal-Token` ile korunuyor (`shared/internal_auth.py`; token
  tanımsızsa 503) ve Vercel kapısı `/internal` yollarını kesiyor.
- **Redis kalıcılığı yok:** yeniden başlatmada stream'ler kaybolur. Gömülü worker işi
  anında tükettiği için pencere dar.
- **Vercel Hobby ticari kullanıma kapalıdır** (ToS); bitirme/portfolyo projesi için uygun.

## Geri dönüş

Bu dağıtım `deploy/k8s/` setinin yerine geçmez. GKE hedefi duruyor: orada worker'lar
ayrı Deployment'lar, servisler ClusterIP (dışa kapalı), veritabanları ayrı ve gateway
nginx'tir. Gömülü worker modu yalnızca `GOMULU_WORKERLAR` env'i verildiğinde çalışır;
verilmezse kod eskisi gibi davranır.
