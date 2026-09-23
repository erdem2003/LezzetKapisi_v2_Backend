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

Ücretsiz planda tek Postgres **örneği** var, ama Render'ın verdiği rol `CREATEDB`
yetkisine sahip: o örnekte dört ayrı veritabanı açıldı — `auth_db`, `user_db`,
`business_db`, `menu_db`. **Database-per-service kuralı canlıda da aynen geçerli**,
şema hilesine gerek kalmadı. Her servis yalnızca kendi DSN'ini bilir.

(`shared/db.py` içindeki `DB_SCHEMA` desteği duruyor ama kullanılmıyor: tek veritabanı
dayatan bir sağlayıcıya taşınırsak gerekecek.)

## Kurulum adımları

### 1. Bağlantı bilgileri
`.env.render` dosyasına (repoya girmez) iki değer:
- `POSTGRES_EXTERNAL_URL` — Render panosu → Postgres → Connections → External Database URL
- `REDIS_INTERNAL_URL` — Render panosu → Key Value → Connections → Internal Key Value URL

### 2. Migration
Önce dört veritabanı açılır (`CREATE DATABASE auth_db;` …), sonra her biri için:
```
python -m scripts.uzak_migration --dsn ".../auth_db?sslmode=require"     --servis auth
python -m scripts.uzak_migration --dsn ".../user_db?sslmode=require"     --servis user
python -m scripts.uzak_migration --dsn ".../business_db?sslmode=require" --servis business
python -m scripts.uzak_migration --dsn ".../menu_db?sslmode=require"     --servis menu
```
Uygulanan: auth 4 · user 3 · business 17 · menu 11 migration. Doğrulandı:
PostGIS 3.6, `cities` 81, `districts` 973.

Dış erişim varsayılan olarak kapalıdır; migration için Render → Networking →
PostgreSQL Inbound IP Rules'a izin kaydı eklenir (şu an `0.0.0.0/0`).
Betik dbmate ile uyumludur: `-- migrate:up` bölümünü çalıştırır, `schema_migrations`
tablosuna yazar, ikinci çalıştırmada uygulanmışları atlar.

### 3. Servisler
`render.yaml` blueprint'i altı servisin tamamını tanımlar; Postgres ve Key Value
blueprint'te DEĞİLDİR (ayrıca oluşturuldu, aynı adla çakışmasın diye çıkarıldılar).
Panodan "New Blueprint Instance" → repo + dal `render` seçilir. `sync: false` işaretli
sırlar kurulum ekranında elle girilir (21 alan):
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

## Canlı kaynak kimlikleri (23.09.2026)

| Kaynak | Render ID | Adres |
|---|---|---|
| lezzet-auth | `srv-dapout6gekts73em1bbg` | https://lezzet-auth.onrender.com |
| lezzet-user | `srv-dapout6gekts73em1bcg` | https://lezzet-user.onrender.com |
| lezzet-business | `srv-dapout6gekts73em1ba0` | https://lezzet-business.onrender.com |
| lezzet-menu | `srv-dapout6gekts73em1bjg` | https://lezzet-menu.onrender.com |
| lezzet-media | `srv-dapout6gekts73em1bkg` | https://lezzet-media.onrender.com |
| lezzet-chatbot | `srv-dapout6gekts73em1bd0` | https://lezzet-chatbot.onrender.com |
| lezzet-postgres | `dpg-dapeanajnfac7385tid0-a` | dört veritabanı: auth_db · user_db · business_db · menu_db |
| lezzet-redis | `red-dape8rqjnfac7385mveg` | `redis://red-dape8rqjnfac7385mveg:6379` (iç ağ) |
| Blueprint | `exs-dapoq53bc2fs73bh1qp0` | dal `render`, otomatik senkron açık |

## Vercel kapısı (kuruldu)

- Proje: `lezzet-kapisi` (Vercel Hobby, takım `education-2866`)
- Repo: `erdem2003/LezzetKapisi_v2_Backend`, **production dalı `render`**
- Root Directory: `web` · Framework preset: Other · build komutu yok (statik + rewrite)
- Yollar `web/vercel.json`'da: `/auth/*`, `/user-api/*`, `/business-api/*`, `/geo/*`,
  `/cekilis/*`, `/menu-api/*`, `/media/*`, `/chatbot/*` ilgili Render servisine gider;
  `^/[^/]+/internal` **404** ile kesilir; `/durum/<servis>` ilgili servisin `/health`'ine
  bakar.
- Mobil uygulamanın `BASE_URL`'i bu Vercel adresidir.

## Uçtan uca canlı test (23.09.2026)

Tamamı `https://lezzet-kapisi.vercel.app` üzerinden, yani Vercel kapısı → Render servisi
→ Postgres/Redis zinciriyle:

| Adım | Sonuç |
|---|---|
| `POST /auth/register` ×2 (user + business) | 201, satırlar `auth_db`'de |
| mail worker | `stream:mail` tüketildi (auth sürecinde, `logger: mail-worker`) |
| mail gönderimi | **BAŞARISIZ** — `[Errno 101] Network is unreachable` |
| `POST /auth/login` ×2 | 200, JWT alındı |
| `POST /business-api/businesses` | 201 (rol kontrolü çalışıyor: yalnız `business` rolü) |
| `POST /businesses/{id}/star` (4 yıldız) | 200, `verification_level: 0` |
| rating worker | `average_star=4`, `count_star=1` — **event → worker → internal recompute zinciri canlıda çalışıyor** |
| `DELETE /auth/account` ×2 | 200; account worker `auth_db`, `businesses` ve `business_stars` kayıtlarını temizledi |
| `/geo/cities` | 81 il (PostGIS veritabanı canlı) |
| `/auth/internal/...` | 404 — iç uçlar Vercel kapısında kesiliyor |

Test hesapları ve işletme, kendi silme akışıyla temizlendi; canlıda artık yok.

### Bilinen engel: Render giden SMTP'yi kapatıyor

Render, 25/465/587 portlarına giden bağlantıları tüm planlarda engeller (spam önlemi).
`smtplib` ile Gmail'e bağlanmak bu yüzden imkânsız; hata `Network is unreachable`.
Kodda hata yok — aynı worker lokalde ve K8s'te çalışır.

**Çözüm:** mail worker'ın gönderim adımı HTTPS tabanlı bir sağlayıcıya (Brevo / SendGrid /
Resend) taşınmalı; 443 açık. Kuyruk, consumer group, retry ve DLQ mantığı aynı kalır —
değişen yalnızca `_gonder()` fonksiyonu ve env (`*_API_KEY`). Bu yapılana kadar doğrulama
kodu e-postası gitmez, yeni kullanıcı hesabını doğrulayamaz.

Test sırasında biriken başarısız mail işleri `stream:mail:dlq` içindedir.

## Mail: SMTP yerine HTTP taşıyıcı

`workers/mail_worker/mailer.py` artık iki taşıyıcı tanıyor, `MAIL_SAGLAYICI` env'i seçer:

- `smtp` (varsayılan) — compose ve K8s'te eskisi gibi çalışır, hiçbir şey değişmedi.
- `brevo` — gönderimi `https://api.brevo.com/v3/smtp/email` üzerinden yapar (port 443,
  Render'ın engeline takılmaz). `BREVO_API_KEY` ve `MAIL_FROM` env'leri gerekir.

Canlıda açmak için: Brevo hesabı → gönderen adresi doğrula → API anahtarı üret →
`lezzet-auth` servisine `MAIL_SAGLAYICI=brevo`, `BREVO_API_KEY=...`, `MAIL_FROM=<doğrulanmış adres>`.
Kuyruk, consumer group, retry ve DLQ mantığı değişmedi; `stream:mail:dlq`'daki eski işler
elle yeniden işlenebilir.

Testler: `tests/test_mailer_saglayici.py` (ağa çıkmaz, taşıyıcı seçimi ve Brevo gövdesi).

## Demo verisi

`scripts/demo_veri.py` canlıya gezilebilir bir içerik basar: 3 işletme (profil + 3'er
menü öğesi), 3 kullanıcı, 6 yıldız + 6 yorum. Hepsi public API üzerinden gider; tek
istisna demo hesaplarının `email_verified` alanının doğrudan işaretlenmesidir (doğrulama
kodu e-postayla gider ve DB'de yalnızca hash'i vardır). Betik yalnızca kendi ürettiği
`erdemk2330+demo-*` hesaplarına dokunur.

```
python -m scripts.demo_veri        # üret
python -m scripts.demo_veri --sil  # hesapları sil (account worker kalanı temizler)
```

Görseller `picsum.photos` üzerinden gelir — Media/GCS gerekmez, alan yalnızca URL ister.

## Canlı doğrulama — demo verisiyle (23.09.2026)

Demo verisi basıldıktan sonra canlı adres üzerinden ölçülenler:

| Kontrol | Sonuç |
|---|---|
| İşletme listesi (`/business-api/businesses?city=01\|35\|06`) | 3 işletme, ortalamalarıyla |
| Rating worker | `average_star` 4.5 · 4.25 · 4.75 — altı oyun aritmetiği birebir doğru |
| Menü (`/menu-api/menu?business_id=…`) | 9 öğe, fiyatlarıyla |
| PostGIS (`/business-api/nearby?lat=39.9208&lng=32.8541&radius_m=5000`) | Çankaya'daki işletmeyi buluyor |
| Chatbot (`/chatbot/send_prompt`) | 200 — "Ankara'da tatlı nerede yenir?" sorusuna demo işletmeyi puanı ve ortalama fiyatıyla öneriyor |

Chatbot yanıtı tek başına şunların hepsini kanıtlıyor: Chroma deposunun açılışta
kurulması, OpenAI anahtarı, LangGraph tool akışı, `INTERNAL_TOKEN` ile business/menu
iç uçlarına servis-arası HTTP.

### Yolda çıkan ve düzeltilen hata

Menü ekleme 500 veriyordu: `column "diet_tags" of relation "menu_items" does not exist`.
İlk migration turunda menu_db'nin 13 dosyasından yalnızca 11'i uygulanmıştı — betik
zaman aşımına uğramış, eksik kalan iki dosya fark edilmemişti. İkisi uygulandı ve
`scripts/uzak_migration.py` artık bitişte dosya sayısı ile `schema_migrations` sayısını
karşılaştırıp tutmuyorsa hata veriyor.

## Mobil uygulama canlıya bağlandı

`LezzetKapisiv2` deposunda (ayrı repo):

- `local.properties` → `API_BASE_URL=https://lezzet-kapisi.vercel.app/`
  (dosya .gitignore'da; yerel geliştirmeye dönmek için `http://10.0.2.2:8080/`)
- `RetrofitClient.kt` → okuma zaman aşımı 30 sn'den **70 sn**'ye çıkarıldı, bağlantı 20 sn.
  Sebep: uykudan kalkan Render servisi ilk istekte ~50 sn sürebiliyor; 30 sn'de istemci
  vazgeçip kullanıcıya "bağlantı hatası" gösteriyordu, oysa istek başarılı olacaktı.
- Kapıda `food-classification` yolu artık **JSON gövdeli 503** döndürüyor
  (`web/kapali.json`). Öncesinde Vercel'in HTML 404 sayfası dönüyordu ve mobil istemci
  JSON bekleyip ayrıştırma hatası veriyordu. Servis canlıda yok; bu yanıt bunu açıkça söylüyor.

Uygulamanın kullandığı yol önekleri — `business-api`, `menu-api`, `user-api`, `auth`,
`chatbot`, `geo`, `media` — kapı kurallarıyla birebir örtüşüyor.
