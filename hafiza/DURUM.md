# Lezzet Kapısı v2 — Durum ve Mimari Kararlar

> "Şu an neredeyiz, hangi karar neden verildi" dosyası.
> Sıradaki işler ve madde ayrıntıları burada değil: `RAKIP_ANALIZI.md` (pano) ve `faz0–4.md`.
>
> **Son güncelleme:** 2026-10-04

---

## 1. Şu an neredeyiz (snapshot)

**Backend:** **8 servis + gateway + 6 worker**, **146 route** (22'si internal → 124'ü dışa açık),
**536 test yeşil** (2026-10-04 tam paket), **35 migration**. Yazılmamış servis kalmadı.

> Sayılar 2026-08-23'te KODDAN yeniden sayıldı. Önceki değerler (4 worker / 89 uç / 135 test)
> aylar önce doğruydu ve güncellenmemişti; README de 246 test / 3 worker / 16 migration diyordu.
> Üçü de aynı turda düzeltildi — bir jüri README'deki sayıyı kodda doğrulayamazsa dokümanın
> tamamının güvenilirliği sarsılır, bu proje dokümanla övündüğü için bedeli daha ağır.
**Mobil:** 84 Kotlin dosyası, Compose + MVVM + Retrofit, Firebase tamamen temizlenmiş.
İkisi de git altında; `./gradlew compileDebugKotlin` yeşil.
**Faz 9 (2026-09-26):** admin paneli genişletmesi (#71–#75) bitti — askıya alma (üç katman,
anında), canlı istatistik (Prometheus'suz), 4 kurallı şüpheli etkinlik uyarıları, sistem sağlığı +
DLQ + denetim kaydı (event-driven, audit worker). Mobil 4 ekran seçilen Figma'ya göre. Bkz. `faz9.md`.

**Mimari karar (2026-09-26) — askı bayrağı kuyruk Redis'inde:** cache Redis `allkeys-lru`
güvenlik durumunu sessizce tahliye edebilirdi; kuyruk `noeviction`. Redis düşükse fail-open
(refresh zaten reddedilir, en geç 15 dk). Reddedilen alternatif: yalnız refresh silmek
(eldeki access token 15 dk daha çalışırdı).

**Faz 8 (2026-09-25):** message servisi + mobil mesajlaşma (#63–#69) bitti; yerel compose +
emülatörde iki hesap + işletmeyle uçtan uca denendi. Mesajlaşma testleri **72 yeşil**.
Kalan: #70 canlı Render adresi ve `--scale message=2` / k6 WebSocket ölçümü.

**Mimari karar (2026-09-25) — mobil WebSocket oturuma bağlı, ekrana değil:** `LezzetApp`
token akışını dinler; giriş → bağlan, token yenilenince yeni token'la yeniden bağlan, çıkış →
kapat. Ekran başına soket açmak hem bağlantı sayısını katlardı hem de başka ekrandayken gelen
"yeni mesaj / istek" olaylarını kaçırırdı. Reddedilen alternatif: ekranların kendi soketini
açması (ilk taslak böyleydi ve hiç bağlanmadığı test turunda ortaya çıktı).

**Mimari karar (2026-09-25) — push her mesajda, bastırma istemcide:** sunucu alıcının
WebSocket'le bağlı olmasına bakıp push'u kesmiyor artık. Bağlılık "o sohbeti görüyor"
anlamına gelmiyordu ve çok replica'da yalnız yerel süreç için biliniyordu. Aynı sohbet
ekrandaysa mobil (`AktifSohbet`) bildirimi çizmez. Bedel: uygulama açıkken de FCM çağrısı.
FCM jetonu sunucuda (`auth_db.device_tokens`) kalıcı; cihaz kurulumuna ait, çıkışta silinir.

**Güvenlik ve tutarlılık turu (2026-09-25)** — backend + mobil iki denetim, 10 kritik/yüksek
bulgu düzeltildi (her biri testli; yeni: `tests/test_auth_guvenlik.py`, `tests/test_denetim_duzeltmeleri.py`):
- **Hesap ele geçirme kapatıldı — doğrulama ŞİFRE de ister.** Doğrulanmamış hesaba yeniden kayıt
  şifreyi ezebiliyor (squatting'e karşı bilinçli); şifre sorulmayınca saldırgan kurbanın hesabını
  kendi şifresiyle doğrulatabiliyordu. Reddedilen alternatifler: "yeniden kayıt şifreyi değiştirmesin"
  (bu kez squatting geri gelir), "kod bir kayıt isteğine bağlansın" (son kaydı yapan yine kazanır).
- **Auth hız sınırı uygulamada** (canlıda nginx yok): login e-posta 10/15dk + IP 30/15dk, register,
  verify, resend. Canlıda doğrulandı: 11. hatalı giriş 429. Yeniden kayıt artık gönderim sayacını
  sıfırlamıyor (1 saatlik pencere).
- Doğrulama kodu DLQ'ya/ERROR loguna düz metin düşmüyor (`shared/consumer.maskele`).
- Refresh rotasyonu koşullu UPDATE (eşzamanlı iki yenileme iki zincir doğurmuyor).
- **Çekiliş sonucu tek transaction** (+ çekiliş satırı FOR UPDATE, katılım penceresi SQL'de);
  worker kalıcı 5xx'te 5 denemeden sonra bırakıyor.
- **Hesap silme çekilmiş çekilişin kanıtını bozmuyor:** skor HMAC(tohum, id:user_id) olduğu için
  satırı silmek de UUID'yi değiştirmek de doğrulamayı bozar; kimlik/profil silinince kalan UUID
  hiçbir kişiye bağlanamayan takma ad → satır kalır. Açık çekilişlerde silinir.
- Yorum düzenleme/silme etiket ve yorum sayaçlarını tutarlı düşürüyor; artışlar SQL'de atomik.
- Mobil: açılışta yenileme kilit altında (iki yenileme → backend tüm oturumları kapatıyordu; bugünkü
  push değişikliği tetiklemişti), 5xx'te oturum silinmiyor, çıkış yerelde anında (sunucu çağrıları
  uygulama kapsamında), oturumsuz bildirim yok + FCM jetonu silinir, API 30 yedeğinde çökme yok,
  WebSocket 1008/401'de sonsuz deneme yerine yenileme, soket durumu senkronize.
- **Açık:** mobil doğrulama ekranının emülatörde UI testi yapılamadı (bilgisayarda boş RAM 0,2 GB,
  emülatör ANR — yığın izi kilitlenme değil, bellek sayfalaması). Sözleşme backend testleriyle kanıtlı.

**Puan:** mimari tasarım **8/10** · teslim edilebilirlik **7/10**
(git ✅ gateway ✅ compose ✅ k8s manifest ✅ — **gerçek kümede dağıtım hâlâ yok**).

> **Son tur (2026-08-21):** Faz 0 · Faz 1 · Faz 2 birlikte ele alındı.
> Ayrıntı ve madde bazında durum: `faz0.md` · `faz1.md` · `faz2.md` ("Bu turda ne yapıldı").
> Kısaca: 4 yeni tablo (`favorites`, `*_comment_votes`, `*_comment_reports`, `price_history`),
> `businesses`'a 5 yeni sütun, `business_comments`'e 4 yeni sütun, yeni `stream:account_deleted`
> + **Account Worker**, hesap bazlı hız sınırı, yapılandırılmış JSON log + uçtan uca request-id,
> tam compose yığını, `deploy/k8s/` manifest seti, 41 yeni test.

> **Son tur (2026-08-23):** #35 Kampanya/duyuru genişletildi — mobil "B — Bilgi yoğun"
> Figma tasarımı puan/mesafe/üç-sekme gösteriyordu, backend'de yoktu. `campaigns_repo.feed()`
> `business_stats` JOIN'iyle `average_star`/`average_star_verified` kazandı, `bugun_biten`
> filtresi eklendi, yeni uç `GET /business-api/campaigns/yakinimda` (`cekilis_repo.nearby()`
> deseninin aynısı). Migration YOK (sütunlar zaten vardı). Ayrıntı: `faz3.md` §#35.
> Test paketi: **278 test yeşil** (3 yeni kampanya testi dâhil).

> **Son tur (2026-08-23, ikinci):** **#51 dilim D** — çekiliş artık **iptal edilebiliyor**
> (yalnız katılım penceresi açıkken, gerekçe zorunlu, katılana `EVENT_PUSH_CEKILIS_IPTAL`,
> ZSET'ten ZREM) ve **erken çektirilebiliyor** (`/simdi-cek` → drand round'u GELECEKTEKİ bir
> round'a yeniden taahhüt + ZSET skoru öne çekilir → çekilişi mevcut worker ~90 sn içinde
> yapar, **kanıt katmanı korunur**). Yeni migration `20260823180000_cekilis_iptal.sql`
> (`iptal_sebebi`, `iptal_edildi_at`, `erken_cekildi`). **KVKK boşluğu kapatıldı:** hesap
> silinince `cekilis_katilimlar` + `cekilis_kuponlar` da siliniyordu — `delete_business_data`
> onlara hiç dokunmuyordu. **293 test yeşil** (15 yeni).
>
> Aynı turda kapatılan iki gizli hata: **push-worker ve cekilis-worker** ne CI imaj
> matrisinde ne `deploy/k8s/40-workers.yaml`'daydı — GKE'ye çıkılsa bildirimler ve
> çekilişler **sessizce** çalışmazdı (hata bile vermezdi: iş kuyrukta/ZSET'te birikir,
> kimse tüketmez).
>
> **Mobil:** "Menüyü kameraya tut" ekranı canlı kamera (CameraX `ImageAnalysis`)
> mimarisinden **tek atışa** döndürüldü ("Menüden yemek bul": fotoğraf çek **ya da**
> galeriden seç → OCR bir kez → sonuç **donar**). Kök neden: `ImageAnalysis` kareleri
> ~640×480 geliyordu (basılı menü yazısı bu çözünürlükte güvenilir okunmuyor) ve sonuç
> listesi 1.2 sn'de bir değişiyordu. Backend **hiç değişmedi** — `menu/match` zaten
> görüntüyü değil, cihazda okunan METNİ alıyor. `assembleDebug` 0 hata + BUILD SUCCESSFUL.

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
| **Message Service** *(Faz 8)* | arkadaşlık (istek/kabul/çıkarma + sessiz filtre), dm + işletme sohbeti, WebSocket + Redis Pub/Sub (ConnectionManager), okundu/yazıyor, kart paylaşımı, işletme engelleme, mesaj şikâyeti + admin kuyruğu, KVKK anonimleştirme. Kendi veritabanı: `message_db` |
| **NLP (BERT)** + **YOLO** | ikisi de `ready=200`, modeller yükleniyor |
| **6 Worker** | Rating · NLP · Mail · Account · Push (stream tüketiciler) + Çekiliş (ZSET yoklayıcı, istisna) — `XREADGROUP` + `XAUTOCLAIM` + `XACK`, izole consumer group'lar |
| **A1 — Git** | Backend + mobil versiyon kontrolü altında. Sırlar ve 473 MB model ağırlığı repo dışında. |
| **E1 — API Gateway (NGINX)** | `:8080` tek kapı. Tek regex 7 internal ucu kapatır; varsayılan kapalı (`location /` → 404). Rate-limit: auth 1r/s, genel 10r/s. **Mobil buna geçti, telefonda doğrulandı.** |
| **C1 — Internal token** | `shared/internal_auth.py`. 7 uç korundu, 5 çağıran güncellendi. `compare_digest` (timing attack) + fail-closed. |
| **B1 — Test iskeleti** | pytest + httpx (ASGITransport, ağ yok) + ayrı `*_test_db`'ler, gerçek migration'lar, `_test_db` güvenlik kilidi. SMTP/kuyruk `autouse` fixture ile sahte. |
| **C2 — SMTP → kuyruk** | Auth artık mail göndermiyor, `stream:mail`'e iş bırakıyor. `services/auth/mailer.py` silindi; **Auth artık SMTP secret'ı istemiyor.** Kuyruk erişilemezse **503** (best-effort DEĞİL). |
| **C3 — Ortak tüketici + DLQ** | `shared/consumer.py` üç worker'ın ortak döngüsü; `main()` başına ~5 satır. 5 başarısız denemeden sonra iş `stream:*:dlq`'ya taşınır. Teslim sayacı bizde değil **Redis PEL**'de. İnceleme: `python -m scripts.dlq`. |
| **C4 — Refresh rotation** | Her yenilemede refresh token değişir; harcanmış token tekrar gelirse tüm oturumlar kapanır. `/auth/logout-all`. refresh JWT'sine **`jti`** eklendi (yoksa rotasyon kendi yeni token'ını iptal ederdi). `logout` **siler**, rotasyon **işaretler**. |
| **D1 — Tekrarları ortaklaştır** | `shared/db.py` → `Database` sınıfı; dört servisin `db.py`'si 61 → **14 satır**. 55 çağrı yeri hiç değişmedi. `services/business/deps.py` silindi. Net **-297/+37 satır**. |
| **F1 — Dockerfile** | 7 servis + 3 worker, multi-stage + non-root `appuser`. Build bağlamı proje **kökü**. AI imajlarında torch **CPU indeksinden**, HF taban modeli build sırasında indirilip `HF_HUB_OFFLINE=1`. **Konteyner 3 gizli hata yakaladı** (Anaconda host'ta maskeliyormuş): auth'ta `redis`, menu'de `httpx` eksik; worker'lar fastapi çekiyordu → `shared/internal_token.py` ayrıldı. |
| **CHATBOT** | LangGraph + RAG + **33 tool** · salt okunur `chatbot_ro` (INSERT/UPDATE/DELETE yetkisi Postgres seviyesinde yok, canlı doğrulandı). Akış: `rag_check → model ⇄ tools → response_generator`. v1'in 49 tool'unun tamamının yeteneği 30 tool'da karşılandı; #14 ile 3 kişiselleştirme tool'u eklenip 33'e çıktı. v2'ye özel: `get_nearby_businesses` (PostGIS), `get_businesses_by_district`, `get_business_labels`, `get_businesses_by_category`. `/chatbot/send_prompt` (+ `/stream` SSE, §2.3b) + `/chatbot/transcribe` (Whisper). **+37 test.** |

| **F2 — Compose doğrulaması** (2026-08-22) | **16 konteyner healthy.** Tek kapı 200 · servis portları 8001–8005 host'a kapalı · dışarıdan internal 404 · tokensiz 401 · `/geo/cities` 81 il · hız sınırı 6 istek sonra 503 · LAN IP'den 200. Gerçek bellek **~1,9 GB** (Docker VM 5,5 GB). |
| **F3 — Çalıştırma profilleri** (2026-08-22) | Ağır servisler `profiles:` ile ayrıldı: `ai` (nlp + nlp-worker + food-classification) ve `chatbot`. `docker compose up -d` yalnız çekirdeği kaldırır (~410 MB). Her servise `mem_limit` (tavan, rezervasyon değil). |
| **F4 — Faz 0/1/2 cihaz testi** (2026-08-22) | Kullanıcı telefonda doğruladı. Faz 0 ✅ (#F6 hariç) · Faz 1 ✅ (8/8) · Faz 2 ✅ (7/7 aktif). Backend 135 test yeşil, mobil `assembleDebug` BUILD SUCCESSFUL. |

| **Faz 3 tamamlandi** (2026-08-22) | 16/16 madde. **246 test yesil** (135'ten), **106 disa acik uc**. Yeni: `stream:push` + Push Worker · 8 yeni tablo · 33 chatbot tool'u (30'dan). Ayrintili gerekce: `faz3.md`. |
| **Faz 4: 6/8** (2026-08-22) | #39 CI · #40 yuk testi · #42 mutabakat · #43 OpenAPI · #44 Idempotency · #45 yedekleme ✅. #38, #41 kullanici karariyla ertelendi. |
| **Olcum sonuclari** (2026-08-22) | `docs/olcumler.md`: cache hipotezi CURUDU (bu olcekte gecikme kazanci yok, durustce yazildi); worker replika x2 = **2.5x** (iki bagimsiz kosum); stream izolasyonu sayisal kanitla dogrulandi. Ölçüm 3 gercek hata buldu (bkz. faz4.md). |
| **Ozellik is akisi** (2026-08-22) | `.claude/agents/` 5 -> 8: `ozellik-planlayici` (kesif, KOD YAZMAZ) · `test-ajani` · `kod-denetci` (KOD DEGISTIRMEZ). Yetki tarifle degil **arac listesiyle** kisitli. `uctan-uca-ozellik` skill'i workflow yoneticisi oldu. |

### 1.1b 📊 Test kapsamı (2026-08-23'te İLK KEZ ölçüldü)

**%76** (4.684 satırın 3.560'ı). Ayar `.coveragerc`, CI her koşumda yazdırıyor (eşik YOK).

| Paket | Kapsam | Not |
|---|---|---|
| `services/auth` | %91 | en iyi kapsanan servis |
| `services/business` | %84 | en büyük yüzey (1.442 satır) |
| `services/user` | %81 | |
| `services/chatbot` | %76 | |
| `services/menu` | %71 | |
| `workers/cekilis_worker` · `workers/push_worker` | %65 · %68 | testleri var |
| **`workers/rating_worker` · `mail_worker` · `nlp_worker` · `account_worker`** | **%0** | **234 satır hiç test edilmemiş** |

> **Ölçümün kendisi bir hata yakaladı.** İlk çalıştırma **%80** dedi; rakam YANILTICIYDI —
> coverage yalnızca *import edilen* dosyaları görüyor, hiçbir testin dokunmadığı 4 worker
> rapora **hiç girmiyordu**. Yani "%80" aslında "ölçülebilenin %80'i"ydi. `.coveragerc`'de
> `source` ile o dosyalar zorla görünür yapılınca gerçek rakam **%76**'ya düştü ve asıl
> bulgu ortaya çıktı. Bu, `docs/olcumler.md`'deki "cache hipotezi çürüdü" kaydıyla aynı
> cinsten: ölçüm, ölçtüğü şey hakkında değil KENDİSİ hakkında bir hata gösterdi.
>
> ⚠️ **4 worker'ın %0 olması gerçek bir boşluk.** Bunlar yıldız ortalamasını hesaplayan,
> mail gönderen, BERT etiketlerini yazan ve KVKK silmesini yürüten worker'lar — sistemin
> sessiz ama kritik kısmı. `shared/consumer.py` (ortak döngü, retry/DLQ/XAUTOCLAIM) **%77**
> kapsanıyor, yani ortak altyapı test altında; kapsanmayan her worker'ın kendi `handle()`
> fonksiyonu ve `service_client`'ı. Bu 4 worker'a `__init__.py` eklendi (ölçüme girsinler
> diye); `cekilis_worker`/`push_worker`'da zaten vardı.
>
> `services/nlp` ve `services/yolo_food_classification` ölçüm DIŞI (`.coveragerc` omit):
> CI'da torch kurulmuyor, bilinçli karar. Bu bir muafiyet değil **bilinen bir boşluk** —
> model çıkarım yolu CI'da hiç koşmuyor.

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

> **Son tur (2026-09-23): CANLI ORTAM AÇILDI — Render + Vercel, ücretsiz.**
> `deploy/k8s/` hâlâ hedef, ama proje artık gerçek bir adreste çalışıyor:
> **https://lezzet-kapisi.vercel.app**. Altı servis Render free web service olarak
> (auth · user · business · menu · media · chatbot), kapı Vercel rewrite'ları, veritabanı
> Render Postgres'te **dört ayrı veritabanı** (database-per-service korundu), Redis tek
> Key Value örneği. Ayrıntı ve kabul edilen bedeller: `docs/dagitim-render-vercel.md`.
>
> Üç mimari uyarlama gerekti, üçü de env ile açılıp kapanıyor — compose ve K8s davranışı
> değişmedi:
> 1. **Gömülü worker** (`shared/embedded_workers.py`): Render'ın ücretsiz planında
>    background worker tipi yok. `GOMULU_WORKERLAR` verilirse worker'lar event'i üreten
>    servisin sürecinde thread olarak döner. Canlıda mail, rating ve account worker'ların
>    gerçekten iş işlediği uçtan uca testle kanıtlandı.
> 2. **Mail taşıyıcısı** (`MAIL_SAGLAYICI=smtp|brevo`): Render 25/465/587 portlarını
>    kapatıyor, `smtplib` "Network is unreachable" veriyor. Brevo HTTP API'si 443'ten
>    aynı işi yapar. Kod hazır, anahtar girilmeyi bekliyor.
> 3. **Chatbot Chroma'sı açılışta kuruluyor** (disk yok, 15 belge birkaç saniyede iner).
>
> Canlıda YOK: nlp (BERT), food-classification (YOLO), nlp-worker, Prometheus/Grafana —
> 512 MB'lık ücretsiz örneğe sığmıyorlar. Media'nın GCS anahtarı ve push worker'ın FCM
> anahtarı 2026-09-25'te Render'a Secret File olarak yüklendi (`gcs-key.json` → lezzet-media,
> `fcm.json` → lezzet-business); görsel yükleme ve push bildirimi canlıda doğrulandı.
>
> ⚠️ **Render'ın ücretsiz veritabanı 22.10.2026'da silinir** — o tarihten önce Neon'a
> taşınmalı (migration betiği hazır: `scripts/uzak_migration.py`).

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

### 2.3 Chatbot artık database-per-service'i ihlal etmiyor (2026-09-16)

**Karar:** Chatbot servisinin `chatbot_ro` rolüyle `menu_db`/`business_db`'ye DOĞRUDAN SQL
bağlantısı kaldırıldı; artık business/menu servislerinin yeni internal HTTP uçlarını
(`internal_headers()` + paylaşılan `httpx.AsyncClient`) çağırıyor — worker'ların internal
silme uçlarını çağırdığı desenin aynısı.

**Neden geri alındı:** Bu doğrudan-okuma v1→v2 geçişinde **bilinçli** bir tasarım kararıydı
("Firestore yerine PostgreSQL read-model", `hafiza/backend.md` eski notu) ama mimari denetim
bunu gerçek bir risk olarak işaretledi: business/menu şema değişikliği chatbot'u API
sözleşmesi olmadan sessizce kırabilirdi, ve chatbot pod'unun iki farklı servisin Postgres'ine
ağ erişimi olması ele geçirilirse etki alanını genişletiyordu. Kısa vadeli kazanç (basitlik),
uzun vadeli mimari saflığa değmedi.

**Yeni uçlar:** business'ta 3 (`internal/businesses`, `internal/businesses/nearby`,
`internal/comments/{id}`), menu'de 6 (`internal/foods`, `internal/categories`,
`internal/categories/{id}/business-ids`, `internal/users/{id}/taste-profile`/`tried-foods`/
`recommendations`). Cities/districts için yeni uç AÇILMADI — business'ta zaten public+cache'li
`/geo/cities`, `/geo/districts` vardı, aynı SQL'i internal altında tekrar açmak kod tekrarı
olurdu.

**Bilinen sınırlama (kabul edildi):** `menu_repo.list_foods` çoklu `business_id` geldiğinde
paralel istekle birleştirip `limit`'e kırpıyor, global yeniden sıralama yapmıyor; `min_votes`
menu tarafında filtre whitelist'ine girmedi, sessizce yok sayılıyor. İkisi de pratik etkisi
düşük (çoğunlukla tek işletme sorgulanıyor; oysuz kayıt zaten ortalamaya göre sona düşüyor).

**Doğrulama:** `chatbot_ro` rolü Postgres'ten KALICI olarak `DROP` edildi (hem `business_db`
hem `menu_db`, `\du` ile temiz olduğu görüldü) — geri dönüş yok, ihlal kod seviyesinde değil
veritabanı seviyesinde de imkânsız hale getirildi. 331 test (tam paket) bir kez tam yeşil
koştu; chatbot alt kümesi (42 test) + business/menu ilgili testler (17+21+10) ayrıca yeşil.

### 2.3b Chatbot cevabı SSE ile akıyor (2026-09-30)

**Karar:** `POST /chatbot/send_prompt/stream` — aynı LangGraph akışı `astream_events(v2)` ile
koşuyor, olaylar `event: durum|token|sifirla|sonuc|hata|bitti` olarak yollanıyor. Eski
`send_prompt` KALDI: mobil YALNIZ akış ucu 404/405 dönerse (eski sunucu) ona düşüyor. Zaman
aşımında düşmüyor — sunucu soruyu almış olabilir, ikinci istek kotadan ve OpenAI'den iki kez yer
(denetim bulgusu). Zaman aşımını önlemek için sunucu 15 sn sessizlikte `: nabiz` SSE yorumu yolluyor
(tool turunda dakikaya yakın bayt akmayabiliyor; mobil OkHttp okuma sınırı 70 sn). Graph ayrı bir
görevde koşuyor; istemci koparsa görev iptal ediliyor, yarım OpenAI çağrısı ücretlenmeye devam etmiyor.
Tool kart verisi döndürdüyse modelin son metni AKITILMIYOR (response_generator ezecek).

**Neden SSE, WebSocket değil:** akış tek yönlü ve istek zaten tek POST. SSE düz HTTP —
JWT, hesap bazlı rate limit (aynı `SOHBET_LIMITI`) ve gateway olduğu gibi çalışıyor; tek ek
ayar tamponlamayı kapatmak (nginx `proxy_buffering off` + uçtan `X-Accel-Buffering: no` +
ingress annotation). Tamponlama açık kalırsa token'lar cevap bitince TOPLU gelir — hata vermez,
sessizce akışı öldürür; canlıda ilk bakılacak yer bu.

**İnce noktalar (kod okuyarak anlaşılmıyor):**
- `sifirla` olayı: model bazen tool çağrısıyla BİRLİKTE ara metin yazıyor ("Bakıyorum…"); o metin
  akmış olur ama asıl cevap `response_generator`'dan gelir. İstemci iki metni yapıştırmasın diye
  tool turu başlarken ekran temizletiliyor. Tam metin `sonuc`ta tekrar geliyor — istemci son hâli oradan kurar.
- Kimlik (`kimlik.ayarla`) üretecin İÇİNDE konuyor: gövde yanıt aşamasında çalışıyor, contextvar'ın
  tool'lara ulaştığı bağlam orası (#14). Testle korunuyor.
- Hata başlıktan SONRA olursa HTTP 200 kalır; hata `hata` olayıyla gelir, yığın izi sızmaz.

**Mobil tarafı (aynı gün):** negatif eylemlere ortak `OnayModal` (çıkış, sil, iptal, kaldır, reddet,
sohbeti temizle); Profil ▸ **Ayarlar** ekranı (şifre değiştir — mevcut `auth/sifre-degistir` ucu,
backend değişmedi; çıkış ve hesap silme buraya taşındı); chatbot sesi mini oynatıcı — duraklat,
kaldığı ms'den devam, baştan; üretilen ses önbellekte tutulur, dönüşte TTS yeniden ÇAĞRILMAZ (ücret).

### 2.3c Ödüllü reklam (AdMob) hakları (2026-09-30)

**Karar:** Ödül hakları kalıcı DB'de değil **Cache Redis**'te (`shared/odul.py`), hız sınırı
sayaçlarıyla aynı yerde — haklar da saatlik/günlük ve geçici; `shared/ratelimit` limit aşılınca
`odul:bonus:{scope}:{sub}` kredisini atomik düşüp isteği geçiriyor. Uçlar user-service'te
(`/user-api/odul/durum|talep|ssv`), yorum analizi kilidi business-service'te
(`/business-api/businesses/{id}/yorum-analizi`, açık değilse 403 + `X-Odul-Gerekli`).
Türler: chatbot +10, tts +10, gunluk_kasa (+5/+5), yorum_analizi (24 saat).
**Günlük tavan YOK** (kullanıcı kararı 2026-09-30: "istediği kadar reklam izleyebilsin"; ilk
tasarımdaki günde 5 / kasa günde 1 kaldırıldı). Dayanak: canlıda her kredi Google'ın imzalı SSV'siyle
doğrulanmış, gelir getiren bir gösterimin karşılığı. Mekanizma duruyor — `GUNLUK_SINIR`'e sayı
yazmak tavanı geri getirir. Kalan korumalar: aynı gösterim iki kez ödül vermez (transaction_id),
bonus 24 saatte biter, dev talep ucu dakikada 10.

**Ödülü kim verir:** canlıda YALNIZ Google'ın imzalı SSV çağrısı (ECDSA, gstatic verifier-keys,
transaction_id ile idempotent). `talep` ucu istemcinin sözüne güvenir; bu yüzden yalnız
`ODUL_ISTEMCI_TALEBI=true` iken açık — compose/yerel varsayılanı true, **Render/k8s'te false
kalmalı**. Neden gerekli: test reklam birimleri SSV çağrısı yollamıyor, yerelde başka yol yok.
Bilinen ödün: Cache Redis `allkeys-lru` — bellek baskısında bir ödül kredisi silinebilir; etkisi
küçük (en kötü kullanıcı bir reklam daha izler), kalıcı DB'ye taşımak her Chef sorusunda
servisler arası çağrı demekti.

**Yorum analizi kilidi neden trend:** temel etiket dökümü işletme detayında zaten herkese açık
ve önbellekli yanıtın içinde; onu kilitlemek hem var olan özelliği geri almak hem sunucuda
uygulanamaz olurdu. Kilit yeni ve daha derin veriye (8 haftalık etiket trendi) kondu.

### 2.3d Sosyal akış — "takip" = arkadaşlık (2026-10-04)

**Karar:** Ana Sayfa'da "Keşfet | Akış" geçişi; akış `GET /business-api/social/akis` (business
servisi). Yeni tablo YOK: kartlar `business_comments` + yazarın `business_stars` satırı (LEFT JOIN);
arkadaş id'leri message servisinden (`message_client.arkadas_idleri`), adlar mobilde user
servisinden — cross-DB JOIN yok. Figma'daki "Takip et" = **arkadaşlık isteği**; ayrı bir takip
grafiği bilinçli olarak kurulmadı (#9 kapsam dışı kararı geçerli: tek yönlü takip yeni tablo +
gizlilik ayarı + soğuk başlangıç demekti). Boş durumda öneri = son 90 günün en çok görünür yorum
yazanları (`/social/oneriler`; ortak arkadaş/rehber sinyali yok).

**İnce noktalar:**
- Sayfalama `created_at < once` imleciyle; OFFSET akışa yeni yorum düşünce aynı kartı iki kez gösterirdi.
- Etiket ADI döner (indeks değil); `classified=false` yorumda boş liste. Mobil "belirsiz"i çizmez.
- Figma kartındaki F/P alanı YOK: F/P menü öğesi puanı, işletme yorumunda karşılığı yok.
- "Yakınımda" filtresi 10 km (PostGIS `ST_DWithin`); konum izni yoksa akış yerine izin kutusu.
- Telefon testinde bulunup düzeltilen (mobil): süzgeç boş dönünce "arkadaşların yorum yazmadı" yazıyordu →
  "Bu filtreye uyan kart yok · Tümünü göster"; profili olmayan kişiler "?" kartıyla öneriliyordu → adı
  çözülemeyen öneri çizilmez.
- **Düzeltilen hata:** `friend-activity` moderasyonla kaldırılmış (`status='removed'`) yorumları da
  döndürüyordu; artık yalnız görünürler. Testli (`tests/test_sosyal_akis.py`, 6 test).

### 2.3e Bildirimler — data-only FCM + markalı özel kart (2026-10-04)

**Karar:** Bildirimler `DecoratedCustomViewStyle` ile çiziliyor: sistem başlığı Android'in, gövde
bizim (`res/layout/bildirim_kart*.xml`): türe göre renkli blok + Tadım pozu (kazanınca Kutlama,
kararda Düşünüyor, rezervasyonda Hazırlıyor/Bekliyor, iptalde Eyvah), kategori etiketi, hap düğme.
Bunun her durumda görünmesi için **backend YALNIZ VERİ mesajı yollar** (`sender.fcm_govdesi`:
`notification` bloğu yok, `android.priority=high`, başlık/metin/kanal `data` içinde). `notification`
bloğu varken uygulama arka plandayken sistem kendi düz görünümünü çiziyordu ve özel kart HİÇ
görünmüyordu (ilk telefon denemesinde değil, kod okunurken yakalandı).

**İnce noktalar:**
- Bilinen bedel: kullanıcı uygulamayı "zorla durdur" yaparsa mesaj gelmez — FCM o durumda
  notification mesajını da teslim etmez, yeni bir kayıp değil.
- Sol üstteki küçük ikon RENKLİ OLAMAZ (Android yalnız alfa kullanır, rengi `setColor` verir).
  Kullanıcı renkli uygulama ikonunu istedi; kısıt anlatıldı, seçim: kartta pozlar kalsın, küçük
  ikon uygulama ikonunun (Tadım yakın çekim) tek renkli yüz silüeti olsun (`ic_bildirim.xml`).
- Maskot PNG'leri ~1200 px; bildirim için 192 px kopyalar (`bildirim_tadim_*.png`) — SystemUI her
  bildirimde tam boy bitmap açmasın.
- Düğmeler bildirimin hedef ekranını açar; bildirimden doğrudan API çağrısı yapılmaz.
- Uygulama adı `LezzetKapisiv2` olarak kalmıştı (bildirim başlığında ve ana ekranda görünüyordu) → "Lezzet Kapısı".

### 2.4 Ortam notları (tekrar tekrar karşımıza çıkıyor)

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
- **Docker imaj derlemesi düşük RAM'de sessizce öldürülür:** 2026-09-15/16'da chatbot imajı
  (langchain/chromadb/openai bağımlılık ağacı ağır) iki kez arka arkaya "sistem belleği az"
  denip harness tarafından durduruldu — host'ta yalnızca ~500 MB boş RAM kalmıştı (WSL2 VM
  `vmmemWSL` tek başına ~4 GB tutuyor + Android Studio/emülatör/tarayıcı üstüne binince).
  Belirti "docker system df" bile bazen "no such file" hatası verdi (yarım kalan build'in
  bıraktığı tutarsız snapshot referansı) — `docker builder prune -f` bunu temizledi. Disk
  değil RAM sorunuysa `docker builder prune` çare değildir, gerçek çare kapatılabilecek ağır
  host süreçlerini (emülatör, gereksiz sekme) kapatmak; olmuyorsa yeniden dene, ikinci
  seferde genelde katman önbelleği zaten var, daha az bellek gerekir.

---

## 3. Açık kalan kararlar

- ~~**Push bildirim tasarımı**~~ **SEÇİLDİ (2026-10-04): C "Markalı Tadım'lı kart"** (Figma Lk_V2 › bildirimler 536:2).
  Uygulandı ve telefonda arka planda doğrulandı; kararlar §2.3e.
- ~~**Sosyal akış (feed) ekranı**~~ **SEÇİLDİ (2026-10-04): B "Hikâye + zengin kart"** (Figma 484:2).
  Backend + mobil bitti, telefonda doğrulandı (2026-10-04). Ayrıntı ve kararlar §2.3d.
- ~~**Uygulama ikonu** — seçim bekleniyor~~ **KAPANDI (2026-09-26):** A "anahtar deliği kaşık" seçildi
  (Figma 325:2). Mobil `res/drawable/ic_launcher_{background,foreground,monochrome}.xml` vektöre çevrildi;
  minSdk 30 → yalnız adaptive ikon kullanılır, `mipmap-*dpi` webp'leri artık devre dışı.
- ~~**Faz 12 grup kararı ekranları**~~ **KAPANDI (2026-10-04):** karar kur **1B**, karar odası **2B**,
  sohbet kartı **3B**. Backend + mobil bitti, telefonda uçtan uca doğrulandı (bkz. `faz12.md`). Figma `xy3LkScXtPdiy2ChxXIbcA` y=14500
  (x=61200 / 62600 / 64450; ortak sonuç x=63890), boş durumlar y=15450. Masaüstü:
  `grup-karari-secenekler.html`. Kararlar: bağımsız karar odası · elle + Öner · çoklu onay.
- ~~**Faz 11 rezervasyon ekranları** — seçim bekleniyor~~ **KAPANDI (2026-09-26):** dört ekranda da
  **B (bilgi yoğun)** seçildi ve uygulandı. Bkz. `faz11.md`.
- ~~**Faz 10 ekranları (anlık doluluk)** — seçim bekleniyor~~ **KAPANDI (2026-09-26):**
  kullanıcı "hepsinin karışımı" istedi; final çerçeveler y=9400 satırında. Keşif rozeti
  için **B (bilgi yoğun)** seçildi (y=10500). Bkz. `faz10.md`.
- ~~**Mesajlaşma ekranları (Faz 8 / #69)** — kullanıcı seçimi bekleniyor~~ **KAPANDI
  (2026-09-25):** üç ekranda da **B (bilgi yoğun)** seçildi; mesajlaşma anahtarı işletme
  panelindeki Mesajlar ekranının tepesinde. Compose'a geçirildi ve emülatörde uçtan uca
  doğrulandı — ayrıntı ve bulunan 9 hata `faz8.md` §#69.

- **Eski chatbot_ro/doğrudan-SQL yorumları temizlenmedi** *(2026-09-16, kapsam dışı bırakıldı)*
  §2.3'teki chatbot mimari düzeltmesi kod ve ana hafıza dosyalarını (backend.md, README.md,
  docker-compose.yaml) güncelledi ama şu dosyalardaki eski açıklamalar hâlâ "chatbot_ro ile
  salt okunur bağlanır" diyor: `services/chatbot/tools/business_tools.py:2`,
  `services/chatbot/tools/food_tools.py:2`, `services/chatbot/graph.py:33`,
  `.claude/agents/backend-mikroservis.md:57`, `.claude/agents/yapay-zeka.md:33,90`,
  `.claude/skills/ai-katmani/SKILL.md:36,169`. Davranışı etkilemiyor (yanlış yorum/doküman,
  yanlış kod değil) — ama bir sonraki ajan oturumu bu dosyaları okuyup eski kuralı hâlâ
  geçerli sanabilir. Ayrı bir hafıza/doküman taraması gerektirir.

- **Faz 3 mobil tasarım dili: Bilgi Yoğun** *(2026-08-22, kullanıcı seçimi — 3 alternatiften "B" etiketliydi)*
  Kampanya akışında üç alternatif sunuldu, bilgi yoğun düzen seçildi: filtre çipleri,
  kompakt kartlar, meta satırı (puan · mesafe), ilerleme çubuğu, aciliyette kırmızı.
  Bu artık Faz 3'ün TÜM ekranları için tasarım dilidir — her ekranda yeniden 3 alternatif
  sunulmuyor; yalnızca düzen kararı gerçekten ayrışan yerlerde seçenek çıkarılır.
  Figma: `4Xgb6kXcquwIrhgyHZtjUB` sayfa `0:1` · Uygulama: `mobil-compose`
  **Not (2026-08-22):** Figma çerçeve adlarında ve Compose kodunda "B" harfi/öneki
  KULLANILMAZ — yalnızca seçim anındaki geçici etiketti. Çerçeveler düz İngilizce sayfa
  adı taşır (`Login`, `Sign Up`, ...); kod tamamen İngilizce, yalnız ekran metinleri Türkçe.

  **Faz 3'ün 8 ekranı bu dilde TASARLANDI** (12 çerçeve, hepsi Auto Layout'lu ve
  düzenlenebilir): kampanya akışı (A/B/C + boş durum) · koleksiyon liste + sıralı detay ·
  profil istatistik/rozet · diyet filtresi alt sayfası · soru-cevap · popüler saatler ·
  sıralama şeffaflığı · OCR menü kaplaması.

  **UYGULAMANIN TÜM EKRANLARI bu dilde TASARLANDI** *(2026-08-22)* — aynı Figma
  dosyasında **34 yeni çerçeve**, dosya toplamı **46**. Satırlar (canvas y):
  `1600` kimlik akışı 8 · `2900` kullanıcı tarafı 8 · `4600` işletme tarafı 10 ·
  `6100` boş/yükleniyor/hata durumları 8. Her satırın üstünde ETIKET metni var.
  Ekranlar `navigation/Routes.kt`'deki **24 rotanın tamamını** karşılar (işletme
  kişiselleştirme sihirbazı 3 çerçeveye, chatbot kullanıcı/işletme görünümüne ayrıldı).
  Metinler ekran kodundaki gerçek Türkçe dizelerden alındı, uydurulmadı.
  **Compose uygulaması — 1. dalga BİTTİ** *(2026-08-22, sonradan İngilizce isimlere geçirildi)*:
  `ui/component/DesignSystem.kt` (ortak parçalar: `AppCard` · `Tag` · `LabeledTextField` ·
  `PrimaryButton` · `SecondaryButton` · `IconBox`) + **giriş (Login) · kayıt (Sign Up) ·
  doğrulama (Email Verification)** ekranları yeniden giydirildi. Figma çerçeve adları da
  düz İngilizce'ye çevrildi (`Login`, `Sign Up`, `Email Verification`, `Gate (loading + error)`,
  `User Onboarding`, `Business Onboarding 1/2/3 of 3`).
  `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0, `^w: ` = 0.
  Uygulama sırasında **Figma iki yerde düzeltildi** (çerçeve tek doğruluk kaynağı):
  uydurma güven şeridi (340 işletme · 12,4B değerlendirme) kaldırıldı — o sayıyı üreten uç yok;
  şifre kuralı `min_length=6` ile, kod süresi `CODE_TTL_MIN=10` ile hizalandı.
  **2. dalga BİTTİ** *(2026-08-22)*: `DesignSystem.kt`'ye `DropdownChip` (şehir/sıralama
  seçici — Discover, Search'te üç yerde tekrarlanan aynı kod tek bileşene indirildi) ve
  `EmptyState` (ikon + başlık + açıklama + isteğe bağlı aksiyon) eklendi. **Keşfet**
  (`DiscoveryHome.kt`) · **Ara** (`SearchScreen.kt`, `SearchContent`) · **Yakınımdaki**
  (`BusinessNearbyScreen.kt`) yeniden giydirildi; paylaşılan satır bileşeni `BusinessRow`
  (`DiscoveryFeed.kt`) `AppCard` + mevcut `AcikKapaliRozeti` (açık/kapalı rozeti) kullanacak
  şekilde güncellendi. `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0, `^w: ` = 0.

  **Önemli mimari not:** `DiscoveryHome` hem kullanıcı hem işletme ana sayfasında (`USER_FEED`
  ve `BUSINESS_FEED`), `SearchContent` hem kullanıcı hem işletme arama sekmesinde
  (`USER_SEARCH` ve `BUSINESS_SEARCH`), `BusinessNearbyScreen` her iki rolde de aynı
  "Yakınımdaki" akışında **BİREBİR PAYLAŞILAN** composable'lar — kod tekrarı yok. Bu yüzden
  bu dalga aslında "İşletme ana sayfa" ve "İşletme ara"yı da kapsıyor; ayrıca bir iş
  gerekmiyor. `ui/screen/DiscoveryFeed.kt`'deki `DiscoveryFeed()` composable'ı ve
  `UserFeedScreen.kt` **ölü koddur** (NavGraph'ta hiçbir rotaya bağlı değil) — dokunulmadı.

  **Figma düzeltildi:** "Kullanici ana sayfa · Kesfet" çerçevesindeki arama kutusu, kategori
  çipleri ve "Fotoğrafla ara" aksiyon kartı **kaldırıldı** — gerçek `DiscoveryHome`'da
  bunların hiçbiri yok (arama kendi sekmesinde yaşıyor, `HomeViewModel`'de query/sonuç alanı
  hiç yok). Tek satır kalan "Yakınımdaki işletmeler" banner'ıyla değiştirildi. Çerçeve
  `Discover` olarak, "Ara · user_search" → `Search`, "Yakinimdaki · business_nearby" →
  `Nearby` olarak yeniden adlandırıldı.

  **3. dalga BİTTİ** *(2026-08-22)*: en büyük iki dosya yeniden giydirildi —
  **İşletme sayfası** (`BusinessPageScreen.kt`, 1033→~1000 satır) ve **Menü detay**
  (`MenuDetailScreen.kt`, 1069 satır). Yeni ortak bileşen eklenmedi; bunun yerine bu iki
  dosyanın kendi yerel `Surface(tonalElevation=...)` kartları `AppCard`/`Tag`'e taşındı
  (menü kartı, puan verme kartı, konum kartı, yorum kartı, etiket dağılımı kartı, istatistik
  kartı, ürün bilgisi kartı, fiyat/performans etiketi, kategori çipi). `MenuDetailScreen.kt`'nin
  kendi **private** `SectionCard`'ı — tarihsel not: `SeksiyonKarti` (`FazBilesenleri.kt`)
  aslında BUNUN public ikizi olarak yazılmıştı çünkü bu private'tı — artık `AppCard`'a
  delege ediyor; imza değişmedi, 7 çağıran nokta dokunulmadan çalıştı. Domain bileşenlerine
  (`IsletmeBilgiKarti`, `YorumOzetiKarti`, `CheckInKarti`, `GuvenliPuanBasligi`,
  `AcikKapaliRozeti`, `YorumEtkilesimSatiri`, `IsletmeCevabiKutusu`, `YorumGuvenRozeti`,
  `ZamRozeti`, `BolgeKarsilastirmaSatiri`) **dokunulmadı** — zaten hazır, yeniden yazmak
  aynı işi iki yerde yapmak olurdu. Ayrıca iki dosyada 4 adet önceden var olan
  (bu dalgayla ilgisiz) `Icons.Filled/Outlined.ArrowBack/TrendingUp` kullanımdan kaldırma
  uyarısı AutoMirrored karşılıklarına çevrilerek düzeltildi — `^w: ` = 0 kuralı dosyaya
  dokunulduğu an geçerli olur. `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0, `^w: ` = 0.

  **Figma düzeltildi:** "İşletme sayfası" çerçevesindeki Sekmeler (Menü / Puanlar & Yorumlar /
  **Soru & Cevap**) satırı kaldırıldı — gerçek ekran sekme değil TEK kaydırmalı liste, ve
  Soru-Cevap özelliğinin ne backend ucu ne route'u var (Faz 3 madde #19, henüz yapılmadı).
  Yerine gerçek koddaki `SectionTitle("Menü", "N ürün")`'e karşılık gelen başlık+rozet satırı
  kondu. Çerçeveler İngilizce'ye çevrildi: `Business Detail`, `Menu Detail`.

  **4. dalga BİTTİ** *(2026-08-22)*: işletme yönetim ekranları yeniden giydirildi —
  **Menü yönetimi** (`BusinessMenuManageScreen.kt`) · **Yemek ekle/düzenle**
  (`BusinessMenuFormScreens.kt`) · **Profil** (`ProfileScreen.kt` → `ProfileContent`, hem
  kullanıcı hem işletme — bu yüzden 5. dalganın "kullanıcı profili" işi de bu dalgada
  bitti) · **Profil düzenle** (`BusinessProfileEditScreen.kt`) · **İstatistikler**
  (`BusinessStatsScreen.kt`) · **Masa QR** (`BusinessQrScreen.kt`).

  `DesignSystem.kt`'ye eklendi: `PrimaryButton`/`SecondaryButton` artık isteğe bağlı `icon`
  slotu ve `SecondaryButton` isteğe bağlı `contentColor` alıyor (Çıkış Yap'ın kırmızı tonu
  için); `LabeledTextField` isteğe bağlı `minLines` aldı (çok satırlı Açıklama alanları için).

  **Mimari düzeltme (önemli):** `FazBilesenleri.kt`'deki **`SeksiyonKarti`** — daha önce
  kendi `Surface(tonalElevation=2dp)` çizimiydi, bilgi yoğun dilin hairline-border kart
  diline hiç geçmemişti — artık `AppCard`'a delege ediyor (imza aynı, `shape` parametresi
  artık etkisiz ama geriye uyumluluk için duruyor; hiçbir çağıran override etmiyordu, grep
  ile doğrulandı). Bu TEK değişiklik üç dosyayı (`BusinessProfileEditScreen`,
  `BusinessQrScreen`, `BusinessStatsScreen`) VE geriye dönük olarak `CheckInKarti`'yi
  (Faz 3 #46/#47, wave 3'te `BusinessPageScreen` içinde kullanılıyor) otomatik düzeltti.
  **Bir kenar-boşluğu regresyonu yakalandı ve düzeltildi:** ilk delegasyonda `AppCard`'a
  margin geçirmeyi unuttum — `SeksiyonKarti` kullanan her kart ekran kenarına yapışırdı;
  `Modifier.padding(horizontal=16.dp)` eklenerek düzeltildi, derleme hatası vermediği için
  yalnız görsel kontrolle (Figma karşılaştırması değil, kod okuması) yakalandı.

  Ayrıca iki dosyada (`FazBilesenleri.kt`, önceki turlarda dokunulmamış) 2 adet önceden var
  olan `Icons.Outlined.TrendingUp/TrendingDown` kullanımdan kaldırma uyarısı AutoMirrored
  karşılıklarına çevrildi. `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0, `^w: ` = 0.

  **Figma'da üç düzeltme:**
  1. **"Kullanici profili"** çerçevesindeki Seviye/rozet/istatistik blokları (Faz 3 #10/#34,
     henüz kod yok) kaldırıldı; gövde tamamen gerçek `ProfileContent`'e göre yeniden kuruldu
     (avatar+ad+alt satır · bilgi kartı · Profili Düzenle · Favorilerim satırı · Çıkış Yap).
  2. **"Isletme profili"** çerçevesindeki bilgi kartı (Telefon/Çalışma/Fiyat segmenti — bunlar
     DÜZENLEME ekranının alanları, görüntüleme ekranının değil) ve "Kampanyalarım" satırı
     (Faz 3 #35, henüz yok) kaldırıldı; gerçek koddaki 4 alana (Açıklama/Adres/Yorum
     sayısı/Değerlendirme) ve gerçek düğme sırasına (Profili Düzenle önce) göre yeniden kuruldu.
  3. **"Hesabımı sil"** her iki profilde tam genişlikte kırmızı düğmeydi; gerçek kodun kendi
     yorumu bunun BİLİNÇLİ bir karar olduğunu söylüyor ("geri dönüşü olmayan bir işlem, Çıkış
     Yap'ın yanında aynı ağırlıkta durmamalı") — küçük, ayırıcı çizgiyle ayrılmış kırmızı
     metin bağlantısına çevrildi. Figma kod tarafından daha iyi gerekçelendirilmiş bir karara
     yenik düştü; önceki turlardaki "Figma her zaman haklı" varsayımı burada tersine döndü.
  Çerçeveler İngilizce'ye çevrildi: `User Profile`, `Business Profile`, `Menu Management`,
  `Add Food`, `Edit Food`, `Business Profile Edit`, `Statistics`, `Table QR Code`.

  **5. dalga BİTTİ** *(2026-08-22)*: kimlik akışının geri kalanı yeniden giydirildi —
  **Kapı** (`GateScreen.kt`) · **Kullanıcı kişiselleştirme** (`UserPersonalizeScreen.kt`) ·
  **İşletme kişiselleştirme sihirbazı, 3 adım** (`PersonalizeScreen.kt`, en büyük kalan
  dosyaydı — 479 satır). `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0, `^w: ` = 0
  (bu turda da dokunulan dosyalarda önceden var olan 1 adet deprecated `menuAnchor()`
  uyarısı yakalanıp düzeltildi).

  **Figma'da iki düzeltme:**
  1. **"Gate"** çerçevesindeki sahte adım listesi ("Token doğrulandı", "Rol okundu" vb.)
     kaldırıldı — `GateViewModel`'in state'i yalnız `destination` ve `errorMessage` taşıyor,
     adım bilgisi hiç yok; olmayan bir ilerlemeyi göstermek yanıltıcı olurdu.
  2. **"User Onboarding"** çerçevesindeki cinsiyet seçimi zaten çip tabanlıydı (dropdown
     değil) — kod da çip tabanlı yapıldı, herhangi bir Figma düzeltmesi gerekmedi. Bu,
     önceki dalgalarda hep "koddan Figma'ya" giden düzeltme akışının tersine bir örnek:
     tasarım kodu bekliyordu, kod tasarıma yetişti.

  **24 rotanın TAMAMI artık Compose'ta gerçek** (kimlik akışı 8 + Discover/Search/Nearby
  paylaşımlı 3 rota-çifti + iş sayfası ikilisi 2 + işletme yönetim 6 + profil paylaşımlı 2).

  **6. dalga BİTTİ** *(2026-08-22)* — **UYGULAMANIN TÜM EKRANLARI artık bilgi yoğun dilde**:
  **Chef sohbet** (`ChatBotScreen.kt`, kullanıcı+işletme paylaşımlı) ve **Fotoğrafla ara**
  (`FotoAramaScreen.kt`) yeniden giydirildi. `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0,
  `^w: ` = 0 (bu turda da 2 adet önceden var olan deprecated ikon uyarısı —
  `Icons.Filled.Send`, `clip` eksik import'u değil, gerçek bir uyarıydı — düzeltildi).

  Sohbetteki sonuç kartı (`SonucKarti`, `LazyRow` içinde sabit 160dp genişlikte) `AppCard`
  KULLANAMADI — `AppCard` her zaman `fillMaxWidth()` yapıyor, yatay kaydırmalı bir şeritte
  bu ölçüyü bozardı. Aynı köşe/çerçeve tokenlarını (16dp, `outline.copy(alpha=0.5f)`) elle
  uyguladım. **Not:** `DesignSystem.kt`'ye ileride bir `FixedWidthCard` eklenebilir ama
  şu an tek çağıran nokta var — soyutlamak erken olurdu.

  **Bilinen Figma sapması (düzeltilmedi, kayda değer):** "Chef sohbet" çerçevesindeki örnek
  karşılaştırma mesajı ("Aspava ile Köfteci Yusuf'u karşılaştır") bir TABLO gösteriyor
  (Yıldız/Yorum/Fiyat satırları, iki değer sütunu). Gerçek `KartSeridi`'de `comparison_food`
  tipi TABLO değil, her zamanki yatay kart şeridi olarak render ediliyor — karşılaştırma
  tablosu diye bir bileşen yok. Mockup'taki örnek konuşma içeriği yanıltıcı olabilir;
  düzeltilmedi çünkü yapısal bir iddia değil (sohbet içeriği örneklemesi), ama biri bu
  çerçeveye bakıp "tablo yapmam mı gerekiyordu" diye sorarsa cevap burada.

  **Küçük cilalar YAPILDI** *(2026-08-22)*: favoriler (`ProfileScreen.kt`) ve yorum boş
  durumları (`BusinessPageScreen.kt` ×2, `MenuDetailScreen.kt`) düz metinden `EmptyState`'e
  taşındı. `assembleDebug` BUILD SUCCESSFUL, dokunulan dosyalarda `^e: `/`^w: ` = 0.
  **Bilerek yapılmayan:** yükleniyor durumlarına iskelet (skeleton) deseni eklenmedi —
  `DiscoveryHome`'un `ShelfCardPlaceholder`'ı zaten (isLoading değil ama) liste boşken gri
  kutu gösteriyor, görsel olarak iskelet gibi okunuyor; diğer ekranlarda tam iskelet sistemi
  kurmak "küçük cila" ölçeğini aşardı. Yakınımdaki'de "izin yok" ile "sonuç yok" hâlâ aynı
  mesaj (bilinçli — VM'e yeni dal eklememek için).
  **Ortam notu:** bu turda disk **6.3 GB**'a düştü, bir derleme normalden çok uzun sürdü
  (5 dk 17 sn) — Docker build cache'i temizlenmeli (`docker builder prune -af`), kullanıcı
  kendisi hallediyor.
  Faz 3'ün 12 önceden tasarlanmış çerçevesi (kampanya, koleksiyon, rozet, diyet filtresi,
  soru-cevap, popüler saatler, sıralama şeffaflığı, OCR) backend'i henüz olmayan özellikler —
  Compose'a geçmeden önce ilgili Faz 3 maddesi uygulanmalı.

  **QR check-in hatası bulundu ve düzeltildi** *(2026-08-22, kullanıcı bildirdi:
  "rastgele bir QR kod okuduğumda da kabul ediyor")*: `services/business/routers/businesses.py`
  `create_check_in` ucunda aktif-ziyaret kısayolu QR doğrulamasından ÖNCE çalışıyordu — bir
  kez check-in yapmış kullanıcı sonrasında okuttuğu QR ne olursa olsun (rastgele/bozuk) 200
  alıyordu, çünkü kısayol QR'ı hiç değerlendirmeden dönüyordu. Güvenlik açığı değildi
  (kademe yükselmiyordu) ama yanlış geri bildirim veriyordu. QR kontrolü kısayoldan önceye
  taşındı; gerileme testi eklendi (`tests/test_faz25_checkin.py::test_aktif_ziyaret_varken_de_sahte_qr_reddedilir`,
  düzeltmeden önce başarısız olduğu `git stash` ile doğrulandı). 32 check-in testi geçiyor.
  Mobilde de UX netleştirildi: "QR okut"a basıp taramayı iptal edince artık sessizce
  konuma düşülmüyor (`BusinessPageScreen.kt`, `onQrOkut`).

  **34 çerçevenin TAMAMI Figma ile birebir karşılaştırıldı** *(2026-08-22, kullanıcı isteği:
  "figmadaki sayfalarım ile mobil sayfalarım birebir aynı değil")* — önceki dalgalarda
  bazı ekranlar hızlı geçilmiş, gerçek farklar kalmıştı. Bulunan ve düzeltilen gerçek
  farklar (uydurma özellik EKLENMEDİ, yalnız var olan kod/tasarım eşitlendi):
  - **İşletme kişiselleştirme sihirbazı** (3 adım): Adım 1'de eksik karakter sayacı +
    "İpucu" kartı, Adım 2'de İl/İlçe alt alta değil yan yana olmalıydı, Adım 3'te tamamen
    yanlış başlık metinleri + eksik ikon + eksik "Özet" kartı eklendi.
  - **Kullanıcı kişiselleştirme**: foto kartı dikey/ortalı yerine Figma'daki yatay karta
    çevrildi, eksik "Neden soruyoruz?" kartı eklendi.
  - **Arama** (paylaşımlı): eksik fiyat segmenti filtresi eklendi (`priceLevel` repository/uç
    katmanında zaten vardı, ekran hiç sormuyordu) — yeni `SearchViewModel.togglePriceLevel`.
  - **Yakınımdaki**: eksik "1 km" yarıçap seçeneği + bilgi satırı eklendi.
  - **Fotoğrafla ara**: tanınan kategori kartı düz metinden vurgulu karta çevrildi, başlık
    "Yakınındaki en iyi [Kategori]" formatına getirildi.
  - **İşletme sayfası + Menü detay** (en büyük yapısal fark): ikisi de hâlâ eski "koyu
    gradient + üstüne beyaz metin" kapak tasarımını kullanıyordu (Faz 1/2'den kalma),
    Figma'nın "sade kapak + kapağın ALTINDA ayrı beyaz başlık bölümü" diline hiç
    geçirilmemişti. `BusinessHeader`/`MenuHeroSection` sadeleştirildi (yalnız kapak +
    Geri/Favori rozetleri), yeni `BusinessTitleSection`/`MenuTitleSection` eklendi (isim +
    puan + açık/kapalı ve fiyat segmenti rozetleri + Yol tarifi al/Buradayım aksiyonları).
    Menü detayda "Ürün bilgisi" kutu-grid'den Figma'nın satır-liste formatına çevrildi.
    Menü sayfasının eski AppBar'ı kaldırıldı (Figma'da yok, header'ın kendi overlay'i var —
    aynı bilgi iki kere çiziliyordu).
  - **İşletme ana sayfa** (en büyük içerik farkı): eskiden kullanıcı Keşfet ekranıyla
    (`DiscoveryHome`) AYNI curated-raf gövdesini paylaşıyordu — Figma dosyasındaki gerçek
    çerçeve TAMAMEN FARKLI bir tasarım (günlük istatistik özeti + Yemek ekle/Masa QR
    kısayolları + son yorumlar + öne çıkan ürün). Yanlış varsayımla paylaşılmıştı; yeni
    `BusinessHomeViewModel` + tamamen yeniden yazılan `BusinessFeedScreen.kt` ile düzeltildi.
  - **İşletme ara**: eksik "Rakiplerini de burada görürsün" bilgi kartı + "sen" rozeti
    eklendi (`SearchViewModel.myBusinessId`, işletme hesabı kendi ilanını listede görebilsin).
  - **Yemek ekle/düzenle**: foto alanı düz gri kutudan Figma'daki kesikli-çerçeve + dolu
    ikon kutusu diline çevrildi; YOLO kategori kartı çerçeveli kutuya taşındı.
  - **Masa QR**: QR görseli tek başına duruyordu — işletme adı, kısaltılmış bağlantı metni
    ve "Kod değişmez" rozeti AYNI karta taşındı (yeni `getMyBusiness()` çağrısıyla ad
    çözülüyor); eksik amber-çerçeveli "Fotoğrafı çekilip paylaşılırsa ne olur?" güven
    kartı eklendi.
  - **İstatistikler**: "Günlük hareket" grafiği Figma çerçevesinde HİÇ YOK — gerçek veriye
    dayalı çalışan bir bölüm olduğu için SİLİNMEDİ, yalnızca Figma'nın sıralamasının
    SONUNA taşındı (Dönem→Özet→Yıldız dağılımı→Etiket trendi→En çok konuşulan yemekler
    artık birebir Figma sırası, günlük grafik en altta ekstra bölüm).

  **Bilerek uydurulmayanlar** (Figma çerçevesinde vardı, backend/DTO'da karşılığı yoktu —
  eklemek yanlış/sahte veri gösterirdi): işletme sayfasında "✓ Doğrulanmış" hesap rozeti
  (`BusinessResponse` işletme hesabının doğrulandığına dair alan taşımıyor, yalnız
  yorum/puan doğrulaması var), menü detayında "Diyet: Helal · Glutensiz değil" satırı
  (`MenuItemResponse` diyet/alerjen alanı yok), menü detayında işletme adı satırı
  (`MenuItemResponse` yalnız `businessId` taşır, ad için business_db'ye cross-DB join
  gerekirdi — mikroservis sınırı), yemek formunda "Porsiyon" alanı (backend'de karşılığı
  yok, yalnız `food_description` var).

  `assembleDebug` BUILD SUCCESSFUL her adımda doğrulandı, `^e: `/`^w: ` = 0.
  **Ortam notu:** bu turda disk **1.3 GB**'a kadar düştü (kritik) — birkaç derleme bu
  koşulda geçti ama risk yüksekti; kullanıcı disk temizliğini kendisi yapıyor.

  **Faz 3'ün kalan 8 özelliği (12 çerçeve) de mobile geçirildi** *(2026-08-22)* — bir
  önceki not (yukarıda) bunların "backend'i yok" sandığı 12 çerçeveydi; kontrol edilince
  backend'in **zaten tamamen hazır** olduğu görüldü (Faz 3 16/16 bitmişti), engel yalnızca
  mobil tarafın hiç yazılmamış olmasıydı. Disk 12 GB'a çıkınca (kullanıcı Docker WSL2
  `docker_data.vhdx`'i kendi temizledi) hepsi tek turda kodlandı:
  - **#16 Sıralama şeffaflığı**: `SearchViewModel` artık `search`/`nearby` yerine
    `businesses/discover` çağırıyor, sonucun `sort_label`'ı arama ekranında gösteriliyor.
  - **#11 Diyet/alerjen filtresi**: yeni `DietFilterScreen` (çoklu etiket → `menu/by-diet`).
    Yemek ekleme/düzenleme formuna etiket seçimi eklendi (`BusinessMenuFormViewModel.dietTags`)
    — filtrenin çalışması için işletmenin etiket GİREBİLMESİ gerekiyordu, formda hiç yoktu.
    Menü detayında "Diyet" satırı artık gerçek veriyle geri geldi (önceki turda backend'de
    karşılığı yok sanılıp bilerek atlanmıştı — o not artık geçersiz).
  - **#19 Soru-Cevap** + **#20 Popüler saatler**: `BusinessPageScreen`'e iki yeni bölüm
    (soru sor/cevapla — işletme cevabı rozetli; 7×gün ısı ızgarası, "İLGİ yoğunluğu,
    GERÇEK DOLULUK DEĞİL" uyarısıyla).
  - **#10 · #34 Rozet/istatistik**: yeni `UserStatsScreen` (seviye, sayaçlar, rozet
    ilerleme çubukları) — profil ekranından "İstatistiklerim" ile açılıyor (yalnız kullanıcı).
  - **#6 Koleksiyon**: yeni `CollectionListScreen` (Koleksiyonlarım + Keşfet) ve
    `CollectionDetailScreen` (sıralı öğe listesi, favorites deseniyle aynı N+1 çözümü).
    Yeniden sıralama UI'ı bu turda YAPILMADI (backend ucu hazır, sürükle-bırak ikinci
    dalga işi) — bilinçli kapsam dışı bırakma.
  - **#35 Kampanya/duyuru**: yeni `CampaignFeedScreen` (rol'e göre `campaigns/feed` ya da
    `campaigns/mine`) ve `CampaignCreateScreen` (süre takvim yerine hazır çip: 24 sa/3
    gün/1 hafta). `BusinessPageScreen`'e aktif kampanya şeridi, `DiscoveryHome`'a ve
    `BusinessFeedScreen`'e giriş noktaları eklendi.
  - **#25 OCR menü kaplaması** (en riskli, 🔴): yeni bağımlılık
    `com.google.mlkit:text-recognition:16.0.1` — metin CİHAZDA okunuyor, görüntü sunucuya
    gitmiyor (yalnız satırlar `menu/match`e gidiyor). Canlı kamera akışı yerine galeri
    fotoğrafı kullanıldı (mevcut foto-seçici deseniyle tutarlı, CameraX'e gerek kalmadı).
    Eşleşen satırlar fotoğrafın ÜSTÜNE gerçek OCR kutu koordinatlarıyla (ML Kit
    `boundingBox`) kaplama olarak çiziliyor — `BoxWithConstraints` ile piksel→dp ölçekleme.
  `assembleDebug` BUILD SUCCESSFUL, `^e: ` = 0.

- **#51 İşletme Çekilişi — ✅ KODLANDI (dilim A·B·C·D)** *(2026-08-23, tasarım: `cekilis.md`)*
  > Bu başlık bir süre "TASARLANDI, kodlanmadı" diyordu; kod (router, repo, worker, drand,
  > 2+1 migration, 37 test) çoktan yazılmıştı. **Dilim D** (2026-08-23): işletme çekilişi
  > **iptal edebiliyor** (yalnızca katılım penceresi açıkken, gerekçe zorunlu, katılana
  > bildirim) ve **erken çektirebiliyor** (~90 sn sonra, drand round'u gelecekteki bir
  > round'a yeniden taahhüt edilerek — kanıt katmanı korunur). Ayrıntı: `cekilis.md` §9
  > "Dilim D notu". Tam suite **293 test yeşil**.
  İşletme kendi menüsünden bir ürünü N kişiye çekilişle verir ("5 kişiye kek"). Kazananlar
  **commit-reveal** ile kanıtlanabilir bir çekilişle seçilir; kupon masadaki QR (#47)
  okutularak kullanılır. **Hiç para akmaz** — işletme kendi ürününü pazarlama amacıyla verir.

  **Bir gün önce tasarlanan "Askıda Yemek" (hayırsever ödemeli) TERK EDİLDİ** — sebep teknik
  değil hukuki: üçüncü tarafa para dağıtmak 6493 sayılı Kanun kapsamında TCMB lisansı ya da
  lisanslı PSP'nin pazaryeri ürünü ister (her işletmenin vergi numarasıyla alt üye işyeri
  onboarding'i — sahte restoran kaydı açılamaz). Kullanıcının kararı: *"gerçekten bir ödeme
  altyapısı kuramayacaksam hiç yapmayayım."* O turun analizi `cekilis.md` §12'de "gelecek
  çalışma" olarak korundu (bakiye tablosu yasağı, hata senaryoları, sandbox gerçeği).

  **Mimari karar TERSİNE DÖNDÜ: yeni servis DEĞİL, business-service genişletmesi.** Askıda'daki
  "yeni servis" kararının belirleyici gerekçesi mali kaydın `business_db`'de yaşayamamasıydı
  (`delete_business_data` `check_ins`'i DELETE ediyor). **Mali kayıt olmayınca gerekçe çöküyor** —
  bedava ürün kuponu `campaigns` ile aynı cinsten promosyon verisi. Ters yönde iki argüman:
  (a) kupon kullanımı (QR + PostGIS mesafe + kupon işaretleme) `business_db`'de **tek
  transaction**, ayrı servis bunu senkron iç HTTP'ye çevirirdi; (b) promosyon bayrağı
  `check_ins`/`business_stars`/`business_comments`'a yazıyor ve `recompute_stats`'i değiştiriyor.
  Zamanlayıcı için yeni `cekilis-worker` var (dağıtık bileşen korundu).

  Verilen kararlar: ödül **menüden ürün + adet** (serbest metin değil) · coğrafi kısıt
  **N km yarıçap** (katılım ~10 km, kupon kullanımı 150 m) · katılım eşiği **düşük**
  (doğrulanmış e-posta + hesap yaşı).

  **En kritik tasarım parçası — yorum manipülasyonu koruması:** bu bir değerlendirme
  platformu ve işletmelere "bedava ürün verme" aracı veriyoruz ("5 yıldız verirsen veririm").
  Karar: kupon kullanımının açtığı check-in `promosyon=true` işaretlenir, o pencerede yazılan
  puan **hem `average_star` hem `average_star_verified` hesabından dışlanır**; yorum görünür
  kalır, puan hiçbir ortalamayı etkilemez. Damga kalıcı değil — 24 saatlik ziyaret penceresiyle
  sınırlı.

  **Not:** `services/chatbot/rag/documents.py` BİLEREK güncellenmedi — özellik kodlanmadan
  RAG'i güncellemek chatbot'a var olmayan bir özelliği anlattırırdı. Dilim A ile güncellenecek.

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

### 3.2 Güvenlik denetimi (2026-09-18) — 2 gerçek açık bulundu, ikisi de düzeltildi

Kullanıcı isteğiyle tüm backend'e (SQLi, IDOR, JWT, rate limit, sır sızıntısı, gateway internal
kapatma) statik + canlı zararsız test taraması yapıldı. Temiz çıkanlar: ham SQL her yerde
parametrik (`bagla()` deseni — değer her zaman `$N` ile bağlanıyor, hiç f-string'e raw değer
splice edilmiyor), JWT `algorithms=[...]` sabit (algoritma karışıklığı yok), `.env` doğru
gitignore'da, `/[^/]+/internal(/|$)` gateway regex'i case/encoding/double-slash bypass'larına
kapalı (canlı test edildi), doğrulama kodu 3 denemede rotasyonlanıyor (brute-force korumalı).

**Bulgu 1 — IDOR / yetkisiz dosya silme (media servisi, YÜKSEK).**
`POST /media/images`'daki `old_url` alanı, silinecek objenin ÇAĞIRANA ait olup olmadığını
kontrol etmiyordu — yalnızca URL'in bizim bucket'a ait olup olmadığına bakılıyordu
(`gcs.delete_by_url`). Herhangi bir oturum açmış kullanıcı, herkese açık `profile_photo`/
`food_photo_url` gibi bir URL'i kendi (alakasız) yükleme isteğinde `old_url` olarak göndererek
BAŞKA bir işletmenin/kullanıcının fotoğrafını sildirebiliyordu. **Düzeltme:**
`services/media/routers/media.py` — silmeden önce `old_url`'in `profile_photos/{user.user_id}/`
önekini taşıdığı kontrol ediliyor, taşımıyorsa sessizce atlanıp loglanıyor (upload'ın kendisi
yine başarılı olur — best-effort silme, esas iş bloklanmaz). Canlı doğrulandı: başka kullanıcının
klasörünü işaret eden `old_url` ile yükleme yapıldı → upload 200 döndü, silme atlandı ve
loglandı.

**Bulgu 2 — Zamanlama yan kanalıyla e-posta sızıntısı (auth servisi, ORTA).**
`POST /auth/login`, "hesap yok" ve "şifre yanlış" için AYNI genel mesajı döndürüyordu (niyet
doğruydu — kod yorumunda da yazılıydı) ama `cred is not None and await verify_password(...)`
kısa devresi hesap yoksa bcrypt'i HİÇ çalıştırmıyordu. bcrypt ~100-300ms sürdüğü için "hesap yok"
yanıtı "şifre yanlış" yanıtından ölçülebilir derecede hızlı dönüyor, mesaj aynı olsa da yanıt
SÜRESİ hangi e-postaların kayıtlı olduğunu sızdırıyordu. **Düzeltme:**
`services/auth/routers/auth.py` — hesap yoksa da bcrypt sabit bir dummy hash'e karşı çalıştırılıyor
(`_DUMMY_HASH`), böylece iki durumun süresi eşitleniyor.

İkisi de yeniden derlenip (`docker compose build media auth`) canlı test edildi, ilgili pytest
paketleri (`-k "auth or media or login"`, 22 test) yeşil.

**Kapsam dışı/düşük öncelik (bilerek düzeltilmedi):** nginx `server_tokens` kapatılmamış (versiyon
sızıntısı, düşük risk) · `nlp/requirements.txt`'te `uvicorn>=0.30` hâlâ pinsiz (fastapi'deki gibi
gerçek bir kırılma henüz yaşanmadı, ama aynı sınıf risk — bkz. `faz4.md` #41'deki fastapi pin
bulgusu).

---

## 4. İlgili dosyalar

`RAKIP_ANALIZI.md` (merkez pano) · `faz0.md`–`faz4.md` (madde ayrıntıları) ·
`backend.md` · `mobil.md` · `veri_modeli.md` · `mimari.md` · `rule.md` · `legacy_analiz.md`
