# Lezzet Kapısı v2 — Veri Modeli (Firestore → PostgreSQL)

> v1 Firestore koleksiyonlarının v2 PostgreSQL tablolarına dönüşümü.
> Database-per-service: her tablo **ait olduğu servisin DB'sinde** yaşar. Detay: `mimari.md`, `[[backend]]`.
>
> **ORM YOK:** Tablolara erişim `asyncpg` ile **ham SQL** yazılarak yapılır (SQLAlchemy kullanılmaz). Migration'lar versiyonlu `.sql` dosyalarıyla (`dbmate`/`yoyo`) uygulanır.

---

## 1. Firestore → PostgreSQL Eşleme Özeti

| v1 Firestore Koleksiyonu | v2 PostgreSQL Tablosu | Servis / DB |
|--------------------------|------------------------|-------------|
| `Users` | `users` | User Service / `user_db` |
| (Firebase Auth) | `credentials`, `refresh_tokens` | Auth Service / `auth_db` |
| `Business` | `businesses` | Business Service / `business_db` |
| `Business_comments` | `business_comments` | Business Service |
| `Business_stars` | `business_stars` | Business Service |
| `Business_Menu` | `menu_items` | Menu Service / `menu_db` |
| `Menu_comments` | `menu_comments` | Menu Service |
| `Menu_stars` | `menu_stars` | Menu Service |
| `Menu_price_performance` | `price_performance` | Menu Service |
| `Food` | `food_categories` | Menu Service |
| `Cities` | `cities` | Business Service (ortak referans, `/geo`) |
| _(yeni)_ | `districts` | Business Service (il→ilçe cascading, `/geo`) |

---

## 2. Tablolar (Önerilen Şema)

### auth_db
```sql
-- credentials: kimlik doğrulama
CREATE TABLE credentials (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,          -- bcrypt
    role          TEXT NOT NULL CHECK (role IN ('user','business','admin')),  -- #52: 'admin' 2026-09-17'de eklendi (migration, register API'den asla geçmez)
    email_verified BOOLEAN NOT NULL DEFAULT false,  -- SMTP doğrulama sonrası true
    verified_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Faz 9 (#72) — askıya alma. NULL = aktif; gelecekte bir an = o ana kadar; 9999-12-31 = kalıcı.
    askiya_bitis  TIMESTAMPTZ,
    askiya_sebebi TEXT,                   -- kullanıcıya gösterilir
    -- Faz 9 (#74) — KVKK: DÜZ IP YOK, HMAC(IP_HASH_SECRET, ip); 30 gün sonra tembel NULL'lanır
    kayit_ip_hash TEXT,
    kayit_ip_at   TIMESTAMPTZ
);
-- Not: e-posta doğrulama KODU tabloda tutulmaz; Redis'te TTL ile: verify:{email} = kod (10 dk).
-- Not (Faz 9): askı bayrağı ayrıca KUYRUK Redis'inde askida:{id} (noeviction) — eldeki access
-- token da anında 403 alsın diye; kalıcı gerçek bu kolondur.

-- Faz 9 (#71) — denetim kaydı: kim, neyi, ne zaman karara bağladı. Audit worker yazar.
CREATE TABLE admin_denetim (
    kayit_id    UUID PRIMARY KEY,         -- olayda üretilir → çift teslimde tek satır
    admin_id    UUID NOT NULL,
    islem       TEXT NOT NULL,            -- askiya_alma, yorum_sikayeti_kaldirildi, duyuru, dlq_temizle ...
    hedef_tur   TEXT NOT NULL,
    hedef_id    TEXT NOT NULL,
    ayrinti     JSONB NOT NULL DEFAULT '{}',  -- içerik kararında kullanici_id = içeriğin yazarı
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Faz 9 (#74) — uyarılar anlık hesaplanır; yalnız admin'in kararı saklanır.
CREATE TABLE admin_uyari_karar (
    anahtar    TEXT PRIMARY KEY,
    karar      TEXT NOT NULL CHECK (karar IN ('incelendi','yok_say')),
    admin_id   UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE refresh_tokens (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject_id   UUID NOT NULL,           -- user_id veya business_id
    token_hash   TEXT NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    revoked      BOOLEAN NOT NULL DEFAULT false
);
```

#### `device_tokens` — Faz 3 / #13 *(2026-08-22)*

```sql
CREATE TABLE device_tokens (
    token        TEXT PRIMARY KEY,                -- FCM registration token
    subject_id   UUID NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
    platform     TEXT NOT NULL DEFAULT 'android' CHECK (platform IN ('android','ios','web')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_device_tokens_subject ON device_tokens (subject_id);
```

**Neden `auth_db`:** cihaz jetonu bir KULLANICIYA değil bir **HESABA** aittir ve
`credentials` her iki rolü de (user + business) tutan tek tablodur. `user_db`'de olsaydı
işletme hesaplarına bildirim gönderilemezdi. Desen `refresh_tokens`'ın aynısı.

**Neden `token` birincil anahtar (ayrı id yerine):** aynı jeton başka bir hesaba geçebilir
— telefonunu devreden kullanıcı ya da aynı cihazda ikinci hesapla giriş. `ON CONFLICT
(token)` ile satır **sahip değiştirir**, yenisi açılmaz. Sahip güncellenmeseydi eski
sahibin bildirimi yeni sahibin telefonuna düşerdi; bu bir **gizlilik sızıntısıdır**.

#### Faz 10 — çalışan hesapları (`20260926100000_calisan_hesaplari.sql`)

`credentials` genişletildi:

| Sütun | Tip | Not |
|-------|-----|-----|
| `role` | CHECK'e `'employee'` eklendi | yalnız iç uçtan açılır, `/auth/register`'dan asla |
| `isletme_id` | UUID NULL, self-FK → `credentials(user_id)` ON DELETE CASCADE | işletme silinince çalışanlar da silinir |
| `sifre_degismeli` | BOOLEAN NOT NULL DEFAULT false | JWT `sd` claim'i; ilk girişte şifre değiştirme |

CHECK: `(role = 'employee') = (isletme_id IS NOT NULL)` · indeks `isletme_id`.

### user_db
```sql
-- Güncel hali (2026-07-29 uygulandı). user_id ÜRETİLMEZ = credentials.id (Auth) = JWT sub.
-- BİLİNÇLİ sapmalar (eski User.kt'ye göre): email çıkarıldı (tek kaynak auth_db.credentials),
-- city ilk sürümde çıkarılmıştı (user hareketli → "yakınımdaki" cihaz GPS'inden); 2026-09-28'de
-- kullanıcı kararıyla OPSİYONEL geri geldi (20260928140000_users_city.sql): profil tamamlamada seçilen
-- il, plaka "06" (businesses.city ile aynı biçim). "Yakınımdaki" hâlâ GPS'ten; bu alan onun yerine geçmez.
-- username_lower eklendi.
CREATE TABLE users (
    user_id        UUID PRIMARY KEY,        -- = credentials.id = JWT sub; GENERATE ETMEZ
    username       TEXT NOT NULL,           -- görünen ad
    username_lower TEXT NOT NULL,           -- benzersizlik + arama (büyük/küçük harf duyarsız)
    gender         TEXT,                    -- opsiyonel
    profile_photo  TEXT,                     -- Media (GCS) URL
    city           TEXT,                     -- il plakası "06" (opsiyonel); FK YOK — cities business_db'de
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX idx_users_username_lower ON users (username_lower);
```

#### `favorites` — Faz 1 / #5 *(2026-08-21)*

```sql
CREATE TABLE favorites (
    user_id     UUID NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('business', 'menu')),
    target_id   UUID NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, target_type, target_id)
);
CREATE INDEX idx_favorites_user ON favorites (user_id, created_at DESC);
```

**Neden `user_db`'de:** favori, işletmenin değil **kullanıcının** verisidir — "benim
kaydettiklerim" ekranıyla birlikte okunur. Kullanıcı silinince onunla gitmesi de doğrudur.

**Neden bileşik birincil anahtar (ayrı `favorite_id` yerine):** aynı hedef iki kez
eklenemez, yani "kalbe iki kez bas" **idempotent** olur; ayrıca varlık kontrolü
(`is_favorite`) indeks taraması olmadan anahtar üstünden gelir.

**Neden `target_id`'de FK yok:** hedef başka veritabanlarında (`business_db`, `menu_db`);
**cross-database FK mikroservis sınırını ihlal eder.** Tutarlılık uygulama katmanında
(hedef silinince temizlik) sağlanır.

#### `collections` · `collection_items` — Faz 3 / #6 *(2026-08-22)*

```sql
CREATE TABLE collections (
    collection_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id      UUID NOT NULL,                  -- users.user_id, FK YOK (bilerek)
    title         TEXT NOT NULL CHECK (length(title) BETWEEN 2 AND 100),
    description   TEXT CHECK (description IS NULL OR length(description) <= 500),
    is_public     BOOLEAN NOT NULL DEFAULT false, -- varsayılan ÖZEL
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE collection_items (
    collection_id UUID NOT NULL REFERENCES collections(collection_id) ON DELETE CASCADE,
    target_type   TEXT NOT NULL CHECK (target_type IN ('business','menu')),
    target_id     UUID NOT NULL,                  -- başka DB; cross-db FK YOK
    position      INTEGER NOT NULL DEFAULT 0,     -- koleksiyon SIRALI
    note          TEXT CHECK (note IS NULL OR length(note) <= 280),
    added_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, target_type, target_id)
);
CREATE INDEX idx_collections_public ON collections (updated_at DESC) WHERE is_public;
```

**Neden `user_db`:** koleksiyon kullanıcının verisi — favori (#5) ile aynı gerekçe.

**Favoriden farkı ve VARLIK SEBEBİ: paylaşılabilir olması.** Favori özeldir; koleksiyon
başkasına gösterilir — organik yayılmanın tek ucuz yolu. İkinci fark: **SIRALI**
(`position`), yani "en iyiden en kötüye" bir anlam taşıyabiliyor.

**`is_public` varsayılan FALSE:** paylaşım kullanıcının **açık kararı** olmalı;
"yanlışlıkla herkese açık" bir gizlilik kazasıdır. Özel koleksiyon başkasına **404**
döner, 403 değil — 403 koleksiyonun **varlığını** sızdırırdı.

**Bileşik PK:** aynı öğe iki kez eklenemez → ekleme idempotent.

### business_db
```sql
-- Konum için PostGIS gerekir:
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE businesses (
    business_id        UUID PRIMARY KEY,
    business_name      TEXT NOT NULL,
    business_name_lower TEXT NOT NULL,      -- arama için (index)
    email              TEXT NOT NULL,
    description        TEXT,
    city               TEXT NOT NULL,       -- plaka kodu (kaba filtre)
    district           TEXT,                -- ilçe / mahalle
    address            TEXT,                -- açık adres (metin)
    latitude           DOUBLE PRECISION,    -- enlem
    longitude          DOUBLE PRECISION,    -- boylam
    location           geography(Point, 4326),  -- asıl coğrafi alan (yakınlık sorguları)
    profile_photo      TEXT,                -- GCS URL
    -- ⚠️ SAYAÇLAR BURADA DEĞİL → ayrı `business_stats` tablosunda (aşağıda).
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_business_name_lower ON businesses (business_name_lower);
CREATE INDEX idx_business_city ON businesses (city);
CREATE INDEX idx_business_location ON businesses USING GIST (location);  -- yakınlık sorguları için

```sql
-- Sayaçlar profil tablosundan AYRILDI. (Bu dosya bir dönem ikisini tek tabloda
-- gösteriyordu; gerçek şema budur — 2026-08-22'de düzeltildi.)
CREATE TABLE business_stats (
    business_id     UUID PRIMARY KEY REFERENCES businesses(business_id) ON DELETE CASCADE,
    average_star    DOUBLE PRECISION NOT NULL DEFAULT 0,   -- Rating Worker günceller
    total_star      DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_star      INTEGER NOT NULL DEFAULT 0,
    count_comments  INTEGER NOT NULL DEFAULT 0,            -- yorum ekle/sil'de ±1
    count_clicks    INTEGER NOT NULL DEFAULT 0,            -- detay görüntülemede +1
    -- labels[8]: hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz
    labels          INTEGER[] NOT NULL DEFAULT '{0,0,0,0,0,0,0,0}',   -- NLP Worker doldurur
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()     -- son yeniden hesap zamanı
);
```

**Neden ayrı tablo:** iki tablonun **yazma deseni** taban tabana zıt. Profil nadiren
değişir ve okuması ucuzdur; sayaçlar her yıldızda/yorumda worker tarafından güncellenir.
Tek tabloda olsalardı her sayaç güncellemesi profil satırını kilitler, işletme detayını
okuyan istekler bu yazmaların arkasında beklerdi. Ayrıca `updated_at` yalnız yeniden
hesabı işaretler — profil düzenlemesiyle karışmaz.

-- "Yakınımdaki işletmeler" sorgusu (Business Service · GET /business-api/nearby):
--   SELECT business_id, business_name,
--          ST_Distance(location, ST_MakePoint(:lng,:lat)::geography) AS mesafe_m
--   FROM businesses
--   WHERE ST_DWithin(location, ST_MakePoint(:lng,:lat)::geography, :radius_m)
--   ORDER BY mesafe_m LIMIT :k;
-- Not: location, latitude/longitude'dan türetilir:
--   UPDATE businesses SET location = ST_MakePoint(longitude, latitude)::geography WHERE ...;

CREATE TABLE business_comments (
    comment_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id   UUID NOT NULL,             -- users.user_id
    business_id UUID NOT NULL REFERENCES businesses(business_id),
    comment     TEXT NOT NULL,
    labels      INTEGER[],                  -- NLP sonrası dolar
    classified  BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE business_stars (
    star_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id   UUID NOT NULL,
    business_id UUID NOT NULL REFERENCES businesses(business_id),
    star_value  DOUBLE PRECISION NOT NULL CHECK (star_value BETWEEN 0 AND 5),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (sender_id, business_id)         -- kullanıcı başına tek oy (upsert)
);
```

#### Güven katmanı — Faz 1 / #2 · #3 *(2026-08-21)*

```sql
CREATE TABLE business_comment_votes (
    comment_id UUID NOT NULL REFERENCES business_comments(comment_id) ON DELETE CASCADE,
    voter_id   UUID NOT NULL,          -- users.user_id (BAŞKA DB) — cross-db FK YOK
    vote       SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, voter_id)  -- bir kullanıcı bir yoruma tek oy
);
CREATE INDEX idx_business_comment_votes_voter ON business_comment_votes (voter_id);

CREATE TABLE business_comment_reports (
    report_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    comment_id  UUID NOT NULL REFERENCES business_comments(comment_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'reviewed', 'removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (comment_id, reporter_id)    -- aynı kişi aynı yorumu bir kez bildirir
);
-- Kısmi indeks: moderasyon kuyruğu yalnız 'pending' okur; kapanmış bildirimler indekste yer tutmaz.
CREATE INDEX idx_business_reports_pending
    ON business_comment_reports (created_at) WHERE status = 'pending';
```

`business_comments` yeni sütunları:

| Sütun | Tip | Neden |
|-------|-----|-------|
| `status` | TEXT `visible`/`removed` | Moderasyon. Yorum **silinmez**, gizlenir — sayaç düzeltmesi ve itiraz mümkün kalsın. |
| `reply` · `replied_at` | TEXT · TIMESTAMPTZ | #12 işletme cevabı. Ayrı tablo değil: cevap **tek** ve yorumla birlikte okunuyor. |
| `verified_at_location` | BOOLEAN | #23 "yerinde yazıldı" rozeti. Yazma anında PostGIS ile hesaplanıp **dondurulur** — kullanıcı sonra uzaklaşınca rozet kaybolmasın. |

```sql
CREATE INDEX idx_business_comments_trusted
    ON business_comments (business_id, verified_at_location DESC, created_at DESC);
```

**Neden oy `business_db`'de (kullanıcının verisi olmasına rağmen):** oy **yorumla birlikte**
okunuyor ("bu yoruma 12 kişi faydalı dedi"). Ayrı DB'de olsaydı her yorum listesi
cross-service çağrı gerektirirdi. Kural: **veri, birlikte okunduğu yerde durur.**

#### Zengin profil — Faz 1 / #1 *(2026-08-21)*

`businesses` yeni sütunları: `phone`, `website`, `price_level` (SMALLINT 1–4),
`opening_hours` (JSONB), `amenities` (TEXT[] DEFAULT `'{}'`).

```sql
CREATE INDEX idx_business_amenities  ON businesses USING GIN (amenities);
CREATE INDEX idx_business_price_level ON businesses (price_level) WHERE price_level IS NOT NULL;
```

**Neden `opening_hours` JSONB (ayrı tablo değil):** yalnızca **okunuyor**, gün bazında
sorgulanmıyor; 7 satırlık bir tablo her işletme detayında fazladan JOIN demekti.
**Neden `amenities` dizi + GIN:** "wifi olan yerler" filtresi dizide `@>` ile tek indeksten
gelir; ara tablo bu ölçekte kazanç sağlamıyordu.
**Neden `price_level` kısmi indeks:** çoğu işletmede NULL; NULL'lar indekste yer tutmasın.

#### `check_ins` — Faz 2.5 / #46 *(2026-08-22)*

```sql
CREATE TABLE check_ins (
    check_in_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL,                       -- users.user_id (BAŞKA DB); cross-db FK YOK
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    level       SMALLINT NOT NULL CHECK (level IN (1, 2)),   -- 1 konum · 2 QR+konum
    latitude    DOUBLE PRECISION NOT NULL CHECK (latitude  BETWEEN  -90 AND  90),
    longitude   DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    distance_m  DOUBLE PRECISION NOT NULL CHECK (distance_m >= 0),  -- SUNUCUNUN ölçtüğü
    accuracy_m  DOUBLE PRECISION,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    usable_from TIMESTAMPTZ NOT NULL,                -- created_at + bekleme (#49)
    expires_at  TIMESTAMPTZ NOT NULL,                -- created_at + pencere (24 s)
    CHECK (expires_at > created_at),
    CHECK (usable_from <= expires_at)
);
CREATE INDEX idx_check_ins_active   ON check_ins (user_id, business_id, expires_at DESC);
CREATE INDEX idx_check_ins_business ON check_ins (business_id, created_at DESC);
```

**Neden `business_db`'de:** check-in oluşturmak `businesses.location` + GIST indeksi ister
(yalnız burada) ve işletme yorumu yazılırken doğrulama **aynı sorguda** yapılıyor.
`user_db`'de olsaydı her yorum yazımı servisler-arası çağrıya dönerdi. Kural yine aynı:
*veri, birlikte okunduğu yerde durur* — favori kullanıcıyla, check-in **işletmeyle** okunur.

**Neden ayrı tablo (yoruma sütun değil):** bir check-in TEK BAŞINA bir olaydır ve **birden
çok** değerlendirmeyi yetkilendirir (işletme yıldızı + yorumu + N menü öğesi). Yoruma
gömülseydi menü servisi onu hiç göremezdi.

**Neden pencere SÜTUNDA, sorguda değil:** `now() - interval '24h'` biçiminde hesaplansaydı,
ayar 24 → 6 saate çekildiği an **dün check-in yapmış kullanıcıların hakkı geriye dönük
iptal olurdu**. Sütunda her satır, oluşturulduğu andaki kurala tabi kalır.

**Neden `UNIQUE(user_id, business_id)` YOK:** kullanıcı gelecek hafta gerçekten tekrar
gelebilir; UNIQUE onu sonsuza dek engellerdi. İdempotentlik veri kısıtıyla değil
repository mantığıyla sağlanıyor (açık kayıt varsa yenisi açılmaz).

**TTL temizliği yok, bilerek:** cron/polling proje kuralıyla yasak; süresi dolmuş satır
zaten sorgudan eleniyor. Tek silme gereği KVKK → `stream:account_deleted` akışında
`DELETE FROM check_ins WHERE user_id = $1` (konum + zaman geçmişi kişisel veridir).

#### Kademeli güven sütunları — Faz 2.5 / #48 *(2026-08-22)*

`business_stars` ve `business_comments`:

| Sütun | Tip | Anlamı |
|-------|-----|--------|
| `verification_level` | SMALLINT 0–2 | 0 doğrulanmamış (**puana sayılmaz**) · 1 konum · 2 QR+konum |
| `check_in_id` | UUID FK (SET NULL) | Denetim izi: bu oyu hangi ziyaret yetkilendirdi |

```sql
-- Doğrulanmış ortalama yalnız bu satırları tarar → kısmi indeks küçük kalır
CREATE INDEX idx_business_stars_verified
    ON business_stars (business_id) WHERE verification_level > 0;
```

`business_stats`'a **doğrulanmış ikizler**: `average_star_verified`, `total_star_verified`,
`count_star_verified`, `count_comments_verified`.

**Neden iki takım sayaç (üstüne yazmak yerine):** `average_star`'ın anlamı *tüm oylar*
olarak kalmalı — üstüne yazsaydık chatbot RAG'i, curated `top_rated` rafı ve #12 paneli
sessizce başka bir sayı okumaya başlardı. Hangisinin **gösterileceğine** router karar
verir (eşik kuralı, `TRUST_MIN_VERIFIED`).

**Neden tek sıralı sütun, iki boolean değil:** `> 0` = "sayılır mı", `DESC` = sıralama;
üçüncü kademe (ör. fiş/adisyon) eklenirse şema hiç değişmez.

**#23 geriye uyum:** `verified_at_location` KALDIRILMADI; migration'da `true` olanlar
kademe 1'e taşındı (doğru — o gün QR yoktu) ve sütun eski istemciler için duruyor.

#### `campaigns` — Faz 3 / #35 *(2026-08-22)*

```sql
CREATE TABLE campaigns (
    campaign_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    title       TEXT NOT NULL CHECK (length(title) BETWEEN 3 AND 120),
    body        TEXT CHECK (body IS NULL OR length(body) <= 500),
    starts_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,             -- ZORUNLU
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_at > starts_at)
);
CREATE INDEX idx_campaigns_active ON campaigns (business_id, expires_at DESC);
CREATE INDEX idx_campaigns_feed   ON campaigns (expires_at DESC, created_at DESC);
```

**Neden ayrı tablo (`businesses`'a sütun değil):** bir işletmenin aynı anda birden çok
kampanyası olabilir ve her birinin kendi süresi var; sütun olsaydı tek kampanyayla
sınırlı kalır ve geçmiş kaybolurdu.

**`expires_at` neden ZORUNLU:** süresiz kampanya, unutulmuş kampanyadır. Akışta aylarca
duran ölü duyurular hem kullanıcıyı yanıltır hem akışı çöpleştirir. Süresi dolan kayıt
**silinmez**, yalnız görünmez — silmek geçmişi yok ederdi ve silme işini yapacak bir
cronjob gerektirirdi (proje kuralıyla yasak).

#### `business_questions` · `business_answers` — Faz 3 / #19 *(2026-08-22)*

Soru: `question_id · business_id (FK) · asker_id · question · status · created_at`
Cevap: `answer_id · question_id (FK) · answerer_id · **is_owner** · answer · created_at`

```sql
CREATE INDEX idx_questions_business ON business_questions (business_id, created_at DESC)
    WHERE status = 'visible';
CREATE INDEX idx_answers_question ON business_answers (question_id, is_owner DESC, created_at);
```

**`is_owner` neden yazma anında DONDURULUYOR (sorgu anında hesaplanmıyor):** işletme el
değiştirse bile *"o gün işletme böyle demişti"* bilgisi bozulmamalı. Hesaplansaydı geçmiş
cevaplar yeni sahibin rozetiyle görünürdü.

**Herkes cevaplayabilir** (Google Maps Q&A gibi): çoğu soruyu ("otopark var mı?") oraya
gitmiş bir müşteri işletmeden hızlı cevaplar. İşletmenin cevabı rozetli ve indeks sayesinde
listede önce.

#### `business_verifications` — Faz 3 / #21 *(2026-08-22)*

`business_id (PK, FK) · code_hash · expires_at · attempts · created_at`
+ `businesses.verified_at`, `businesses.verify_method`

**Kod DB'de HASH'li** (`email_verifications` deseni): veritabanına erişen biri kodu okuyup
doğrulamayı geçemesin. `attempts` brute-force freni — 6 hane = 10⁶ deneme, 5 sınırı bunu
pratikte imkânsız kılıyor. Yeni kod eskisini **ezer**: "kod gelmedi" deyip tekrar isteyince
iki geçerli kod dolaşmasın.

**Neden e-posta, SMS değil:** SMS sağlayıcı (para + hesap) gerektiriyor; `stream:mail` +
Mail Worker zaten var → kod gönderimi bedava.

#### `business_view_stats` — Faz 3 / #20 *(2026-08-22)*

`business_id (FK) · dow · hour · views` — bileşik PK.

**⚠️ Bu İLGİ yoğunluğudur, gerçek doluluk DEĞİL.** Google check-in'den üretiyor, biz
görüntülemeden; farkı söylemek özelliği zayıflatmıyor, dürüst kılıyor.

**Neden toplulaştırılmış (her tık için satır değil):** ham tıkları saklamak hem tabloyu
şişirir hem de kullanıcının **gezinme geçmişini tutmak** demek olurdu — KVKK açısından da
istemiyoruz. Burada **KİM olduğu hiç yazılmıyor**, yalnız sayaç artıyor.

**Neden `count_clicks` yetmedi:** o tek bir sayı, ZAMAN bilgisi taşımıyor; "Cumartesi 20:00
yoğun" demek için gün/saat şart.

#### Yorumda fotoğraf ve düzenleme izi — Faz 3 / #7 · #22 *(2026-08-22)*

`business_comments` (ve `menu_comments`) yeni sütunları:

| Sütun | Neden |
|---|---|
| `photo_urls TEXT[]` (CHECK ≤ 3) | Fotoğraflar yorumla **birlikte** okunuyor ve siliniyor; ayrı tablo her yorum listesine bir JOIN daha eklerdi. Sorgulanmıyorlar (kimse "fotoğraflı yorumları" filtrelemiyor) → dizi doğru yapı |
| `edited_at TIMESTAMPTZ` | Şeffaflık: "düzenlendi" etiketi olmadan, işletme cevap verdikten sonra yorumun değiştirilmesi fark edilmezdi. Yorumu yazana değil **okuyana** borçlu olduğumuz şey |

Düzenleme `classified = false` + `labels = NULL` yapıyor: metin değişti, eski etiketler
artık yanlış. Router ardından `stream:comment`'e yeniden iş bırakıyor.

#### #51 — İşletme çekilişi (4 tablo, hepsi `business_db`'de)

**Neden `business_db` ve neden yeni bir servis/DB değil:** kupon kullanımı **tek
transaction**'da üç şey yapıyor — QR imzasını doğrula, PostGIS ile mesafe ölç
(`businesses.location`), kuponu işaretle. Üçü de bu veritabanında. Ayrı bir servis, bunu
kullanıcının yüzüne bakan senkron bir işlemde iç HTTP çağrısına çevirirdi. Ayrıca çekiliş
**promosyon verisidir** (kampanya ile aynı cinsten), mali kayıt değil — hiç para akmıyor,
o yüzden yasal saklama zorunluluğu da yok; işletme silinince CASCADE ile gitmesi doğru.
Tam gerekçe: `cekilis.md` §1–§2.

```sql
CREATE TABLE cekilisler (
    cekilis_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id          UUID NOT NULL REFERENCES businesses(business_id) ON DELETE CASCADE,
    menu_id              UUID NOT NULL,           -- menu_db'de; cross-DB FK YOK (ev kuralı)
    odul_adi             TEXT NOT NULL,           -- SNAPSHOT: işletme ürün adını değiştirebilir
    odul_foto            TEXT,                    -- SNAPSHOT (menu_db'den kopya, NULL olabilir)
    odul_adet            INT  NOT NULL CHECK (odul_adet > 0),
    durum                TEXT NOT NULL DEFAULT 'katilima_acik'
                         CHECK (durum IN ('katilima_acik','cekildi','iptal')),
    taahhut              CHAR(64) NOT NULL,       -- sha256(seed), katılım açılmadan ÖNCE yayınlanır
    seed_aciklandi       CHAR(64),                -- çekilişten SONRA dolar
    katilim_baslangic    TIMESTAMPTZ NOT NULL DEFAULT now(),
    katilim_bitis        TIMESTAMPTZ NOT NULL,
    kupon_gecerlilik_gun INT NOT NULL CHECK (> 0),-- DONMUŞ (ayar değişse de bu satır sabit)
    katilim_yaricap_m    INT NOT NULL CHECK (> 0),-- DONMUŞ
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    drand_round          BIGINT,                  -- taahhüt anında rezerve edilen round
    drand_kullanildi     BOOLEAN NOT NULL DEFAULT false,
    iptal_sebebi         TEXT,                    -- yalnız İŞLETME iptal ettiyse dolu
    iptal_edildi_at      TIMESTAMPTZ,
    erken_cekildi        BOOLEAN NOT NULL DEFAULT false,
    CHECK (katilim_bitis > katilim_baslangic)
);
CREATE INDEX idx_cekilisler_business ON cekilisler (business_id, created_at DESC);
CREATE INDEX idx_cekilisler_feed     ON cekilisler (durum, katilim_bitis);

-- Tohum AYRI tabloda: `SELECT *` ile sızmasın. Erişim tek fonksiyondan (`get_seed`).
CREATE TABLE cekilis_gizli (
    cekilis_id UUID PRIMARY KEY REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    seed       BYTEA NOT NULL
);

CREATE TABLE cekilis_katilimlar (
    cekilis_id UUID NOT NULL REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    user_id    UUID NOT NULL,
    mesafe_m   DOUBLE PRECISION NOT NULL CHECK (mesafe_m >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (cekilis_id, user_id)      -- tek katılım garantisi ŞEMADA
);

CREATE TABLE cekilis_kuponlar (
    kupon_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cekilis_id        UUID NOT NULL REFERENCES cekilisler(cekilis_id) ON DELETE CASCADE,
    user_id           UUID NOT NULL,
    durum             TEXT NOT NULL DEFAULT 'olusturuldu'
                      CHECK (durum IN ('olusturuldu','kullanildi','suresi_doldu')),
    gecerli_bitis     TIMESTAMPTZ NOT NULL,      -- DONMUŞ
    kullanildi_at     TIMESTAMPTZ,
    kullanim_mesafe_m DOUBLE PRECISION,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (cekilis_id, user_id)
);
CREATE INDEX idx_cekilis_kuponlar_user ON cekilis_kuponlar (user_id, durum);
```

**Bilinen ölü değer:** `cekilis_kuponlar.durum = 'suresi_doldu'` **hiçbir kod tarafından
yazılmıyor**; süre dolumu okuma anında `gecerli_bitis < now()` ile anlaşılıyor. CHECK'te
duruyor ama kullanılmıyor — kaldırılmadı çünkü ileride bir temizlik işi yazılırsa yeri hazır.

**`UNIQUE (cekilis_id, user_id)`'ın KVKK sonucu:** kullanıcı hesabını silince kuponu
anonimleştirmek **imkânsız** (aynı çekilişten kazanmış iki silinen kullanıcı aynı anonim
kimliğe düşer, kısıt ihlal olur) → kupon **siliniyor**. Ayrıntı `cekilis.md` §KVKK.

#### #51 — mevcut tablolara eklenen promosyon bayrakları

```sql
ALTER TABLE check_ins         ADD COLUMN promosyon          BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_stars    ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_comments ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;
```

**Neden:** işletmeye "kullanıcıya bedava ürün verme" aracı veriyoruz; kazanan minnet
duygusuyla yüksek puan verir. Kupon kullanımıyla açılan check-in `promosyon = true`
işaretlenir; o pencerede yazılan puan/yorum `promosyon_ziyareti = true` alır ve
`recompute_stats` bunları **hem `average_star` hem `average_star_verified`** hesabından
dışlar. Yorum **görünür kalır**, puan hiçbir ortalamayı etkilemez.

**Damga kalıcı değil:** bayrak yalnız kuponun açtığı 24 saatlik ziyaret penceresine ait.
Kullanıcı üç hafta sonra parasını verip yediği yemek için normal check-in yapıp temiz
yorum yazabilir (`ON CONFLICT ... = EXCLUDED.promosyon_ziyareti` — yapışkan değil).

#### Faz 10 — anlık doluluk + salon (`20260926110000_doluluk_salon.sql`)

| Tablo | Anahtar sütunlar | Not |
|-------|------------------|-----|
| `calisanlar` | calisan_id PK (= auth user_id), business_id FK, ad, email, `yetkiler TEXT[]` | kayit · masa_durum · masa_duzen · rapor |
| `doluluk_anlik` | business_id PK, iceride ≥ 0, kuyruk ≥ 0, kapasite_elle 1–5000, gun, guncellendi_at | gün değişince tembel sıfırlanır; > 45 dk bayat |
| `salon_alanlari` | alan_id PK, business_id, ad (UNIQUE/işletme), tur kat\|bolum, sira, ortam, manzara, genislik 3–30, derinlik 3–30 | manzara: yok · deniz · orman · dag · gol · sehir · bahce |
| `salon_masalar` | masa_id PK, alan_id FK (NO ACTION: masalı alan silinmez), ad, koltuk 1–20, x/y 0–29, genislik/derinlik 1–4, yon 0/90/180/270, sekil, oturma, manzarali, durum, dolu_koltuk, durum_degisti_at | çakışma + sınır kontrolü repoda, alan satırı FOR UPDATE |
| `doluluk_olaylari` | olay_id, business_id, yapan_id, tur (giris · cikis · siparis · kuyruk_* · masa_*), adet, masa_id, sure_dk, created_at | 90 gün; geri al (5 dk); medyan kalma süresi buradan |
| `doluluk_abonelik` | (business_id, user_id) PK, esik 0–1, created_at | eşik altına inince tek push, satır silinir; 3 saatte düşer |
| `doluluk_saatlik` | (business_id, dow 1–7, hour 0–23) PK, toplam_oran, ornek, gun_sayisi, son_gun | ≥ 7 farklı gün → `popular-hours` `kaynak: "gercek"` |

Oran: masa varsa Σ dolu_koltuk / Σ koltuk, yoksa iceride / kapasite_elle. Ayrıntı: `faz10.md`.

#### Faz 11 — masa rezervasyonu (`20260926150000_rezervasyon.sql`)

| Tablo | Anahtar sütunlar | Not |
|-------|------------------|-----|
| `rezervasyon_ayar` | business_id PK, aktif, otomatik_onay, slot_dk 15/30/60, sure_dk 30–240, min_onceden_dk, max_gun 1–90, iptal_son_dk, max_kisi 1–20 | satır yoksa varsayılanlar (kapalı) |
| `rezervasyonlar` | rez_id PK, business_id FK CASCADE, masa_id FK SET NULL, user_id, ad (anlık görüntü), kisi 1–20, `zaman tstzrange`, durum, notu ≤ 200, karar_veren_id, karar_at | **EXCLUDE (masa_id =, zaman &&) WHERE durum IN (bekliyor, onayli, geldi)** — `btree_gist` |

durum: bekliyor · onayli · reddedildi · iptal · suresi_doldu · geldi · gelmedi. `calisanlar.yetkiler`
CHECK'ine `rezervasyon` eklendi. Ayrıntı: `faz11.md`.

### menu_db
```sql
CREATE TABLE food_categories (
    food_id   INTEGER PRIMARY KEY,          -- YOLO cls ile hizalı
    food_name TEXT NOT NULL
);

CREATE TABLE menu_items (
    menu_id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id                UUID NOT NULL,   -- Business Service'e ait (event/HTTP ile doğrulanır)
    food_name                  TEXT NOT NULL,
    food_description           TEXT,
    food_price                 DOUBLE PRECISION NOT NULL DEFAULT 0,
    food_photo_url             TEXT,            -- GCS URL
    category_ids               INTEGER[] NOT NULL DEFAULT '{}',
    active                     BOOLEAN NOT NULL DEFAULT true,
    -- ⚠️ SAYAÇLAR BURADA DEĞİL → ayrı `menu_stats` tablosunda (bkz. business_stats gerekçesi).
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_menu_business ON menu_items (business_id);
CREATE INDEX idx_menu_active ON menu_items (active);

```sql
CREATE TABLE menu_stats (
    menu_id                    UUID PRIMARY KEY REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    average_star               DOUBLE PRECISION NOT NULL DEFAULT 0,   -- Rating Worker günceller
    total_star                 DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_star                 INTEGER NOT NULL DEFAULT 0,
    average_price_performance  DOUBLE PRECISION NOT NULL DEFAULT 0,   -- 0–10; Rating Worker
    total_price_performance    DOUBLE PRECISION NOT NULL DEFAULT 0,
    count_price_performance    INTEGER NOT NULL DEFAULT 0,
    count_command              INTEGER NOT NULL DEFAULT 0,            -- yorum sayısı
    -- menu_statistic[3]: [olumlu, fiyat_problemi, belirsiz] — NLP Worker günceller
    menu_statistic             INTEGER[] NOT NULL DEFAULT '{0,0,0}',
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

Gerekçe `business_stats` ile aynı: profilin okuma deseni ile sayaçların yazma deseni ayrı.

CREATE TABLE menu_comments (
    comment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id  UUID NOT NULL,
    menu_id    UUID NOT NULL REFERENCES menu_items(menu_id),
    comment    TEXT NOT NULL,
    labels     INTEGER[],
    classified BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE menu_stars (
    star_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id  UUID NOT NULL,
    menu_id    UUID NOT NULL REFERENCES menu_items(menu_id),
    star_value DOUBLE PRECISION NOT NULL CHECK (star_value BETWEEN 0 AND 5),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (sender_id, menu_id)
);

CREATE TABLE price_performance (
    price_performance_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender_id            UUID NOT NULL,
    menu_id              UUID NOT NULL REFERENCES menu_items(menu_id),
    price_performance_value DOUBLE PRECISION NOT NULL CHECK (price_performance_value BETWEEN 0 AND 10),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (sender_id, menu_id)
);
```

#### Güven katmanı — Faz 1 / #2 · #3 *(2026-08-21)*

`menu_comment_votes` ve `menu_comment_reports`, `business_db`'deki ikizleriyle **birebir
aynı şemaya** sahiptir (yalnız FK'ler `menu_comments`'e bakar); `menu_comments`'e de
`status` sütunu eklendi. Gerekçeler için `business_db` bölümüne bak — **kasıtlı simetri**:
iki serviste aynı davranışın aynı şemayla karşılanması, ortak mobil bileşenin
(oy/bildir düğmeleri) tek DTO ile çalışmasını sağlıyor.

#### `price_history` — Faz 2 / #24 *(2026-08-21)*

```sql
CREATE TABLE price_history (
    history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    menu_id    UUID NOT NULL REFERENCES menu_items(menu_id) ON DELETE CASCADE,
    old_price  DOUBLE PRECISION,        -- NULL = ilk kayıt (öğe yeni oluşturuldu)
    new_price  DOUBLE PRECISION NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_price_history_menu ON price_history (menu_id, changed_at DESC);
```

**Neden ayrı tablo (menü öğesinde `old_price` tutmak yerine):** zam **rozeti** son iki
kaydı ister ama bölgesel fiyat endeksi (#24) **tüm seriyi** ister; tek sütun geçmişi
taşıyamaz. **Neden `old_price` NULL olabilir:** öğenin ilk fiyatı bir "değişim" değildir;
zam yüzdesi hesabı bu satırı atlar.

#### Kademeli güven — Faz 2.5 / #49 *(2026-08-22)*

`menu_stars`, `menu_comments` ve `price_performance` tablolarına `verification_level`
(SMALLINT 0–2) + `check_in_id` (UUID); `menu_stats`'a doğrulanmış ikiz sayaçlar.

**`check_in_id`'de FK YOK:** hedef satır `business_db`'de. **Cross-database FK mikroservis
sınırını ihlal ederdi**; tutarlılık uygulama katmanında.

**Kararı menu servisi VERMEZ:** konum `business_db`'de olduğu için kademeyi business
servisi hesaplar (`internal/active-check-in`), buraya yalnız **sonuç** yazılır.
Business servisi erişilemezse oy **yine kaydedilir** ama kademe 0 kalır
(fail-open yazmada, fail-closed rozette — bkz. `faz2.md` #49).

**Kota `menu_db`'de sayılır** (`DISTINCT menu_id` üzerinden), çünkü sayılacak şey burada.
Sayaç yerine kimlik kümesi tutulur: menü oyu upsert olduğu için kullanıcı aynı yemeğin
puanını değiştirdiğinde kota tekrar tüketilmemeli.

```sql
CREATE INDEX idx_menu_stars_verified ON menu_stars (menu_id) WHERE verification_level > 0;
CREATE INDEX idx_menu_comments_trusted
    ON menu_comments (menu_id, verification_level DESC, created_at DESC);
```

#### `diet_tags` — Faz 3 / #11 *(2026-08-22)*

```sql
ALTER TABLE menu_items ADD COLUMN diet_tags TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE menu_items ADD CONSTRAINT chk_menu_diet_tags CHECK (
    diet_tags <@ ARRAY['vejetaryen','vegan','glutensiz','laktozsuz',
                       'helal','aci','findik_iceriyor','deniz_urunu']::text[]);
CREATE INDEX idx_menu_diet_tags ON menu_items USING GIN (diet_tags);
```

**⚠️ SAĞLIK NOTU:** yanlış etiket **alerjik kullanıcı için tehlikelidir**. Bu yüzden:
etiketi **yalnız işletme girer** (LLM çıkarımı BİLEREK YOK — "muhtemelen glutensiz" diye
bir şey yoktur), ve sözlük **kapalı**. Serbest metin bırakılsaydı "glutensiz"/"GLUTENSIZ"/
"gluten-free" üç ayrı değer üretir ve filtre **sessizce yanıltırdı**.

Sözlük üç katmanda zorlanıyor: pydantic (kullanıcıya düzgün 422) · DB CHECK (uygulama
atlansa bile veri bozulmaz) · repository (filtrede erken yakala).

Filtre `@>` ile: istenen etiketlerin **HEPSİNİ** içerenler. `&&` (herhangi biri) olsaydı,
alerjisi olan biri için yanlış cevap dönerdi.

#### `_tr_lower()` — Faz 3 / #25 *(2026-08-22)*

```sql
CREATE FUNCTION _tr_lower(TEXT) RETURNS TEXT AS $$
    SELECT lower(translate($1, 'IİıiÇçĞğÖöŞşÜü', 'iiiiCcGgOoSsUu'));
$$ LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE;
```

**Neden gerekli (test yakaladı):** PostgreSQL `lower('MERCIMEK')` → `'mercimek'` yapıyor
ama Türkçe'de büyük `I`'nın küçüğü `ı`'dır. Daha derini: OCR ile menüde yazılan metin
**gerçekten farklı harfler** kullanıyor (noktasız `I` ≠ noktalı `i`) — hiçbir doğru
`lower()` bunları eşitleyemez.

**⚠️ Bu bir ARAMA normalizasyonu, GÖRÜNTÜLEME değil.** Yemek adı kullanıcıya her zaman
orijinal hâliyle gösteriliyor. Kabul edilen yan etki: "sarı" ile "sari" aynı sayılır —
yemek adlarında bu ayrımın anlam değiştirdiği bir örnek yok, OCR gürültüsünü tolere etmek
daha değerli.

### message_db  *(Faz 8 — arkadaşlık + sohbet)*

> Yeni mikroservis, yeni veritabanı. `user_id` / `business_id` değerleri
> `auth_db.credentials.id` ile aynıdır; **cross-db FK YOK**, ilişki JWT + uygulama
> düzeyinde kurulur (users tablosundaki desenin aynısı).

```sql
-- Arkadaşlık isteği. Kısmi UNIQUE: aynı çift için AYNI ANDA tek 'pending'.
CREATE TABLE friend_requests (
    request_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    from_user    UUID NOT NULL,
    to_user      UUID NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending','accepted','rejected','cancelled')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    responded_at TIMESTAMPTZ,
    CHECK (from_user <> to_user)
);

-- Arkadaşlık. Çift DAİMA sıralı (LEAST/GREATEST) → tek satır, tek doğruluk.
CREATE TABLE friendships (
    user_low   UUID NOT NULL,
    user_high  UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_low, user_high),
    CHECK (user_low < user_high)
);

-- SESSİZ FİLTRE: arkadaşlıktan çıkarılan kişinin istekleri yazılır ama
-- alıcının listesinde görünmez. Kullanıcılar arası "engelleme" YOKTUR.
CREATE TABLE ignored_requesters (
    owner_id   UUID NOT NULL,
    ignored_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, ignored_id),
    CHECK (owner_id <> ignored_id)
);

-- İki sohbet türü tek tabloda: 'dm' (iki kullanıcı) ve 'business' (kullanıcı ↔ işletme).
CREATE TABLE conversations (
    conversation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind            TEXT NOT NULL CHECK (kind IN ('dm','business')),
    user_low        UUID NOT NULL,
    user_high       UUID,                -- dm'de dolu
    business_id     UUID,                -- business'ta dolu
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_message_at TIMESTAMPTZ NOT NULL DEFAULT now()   -- liste sıralaması (denormalize)
);

CREATE TABLE messages (
    message_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id   UUID NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    sender_id         UUID NOT NULL,
    sender_role       TEXT NOT NULL CHECK (sender_role IN ('user','business')),
    kind              TEXT NOT NULL DEFAULT 'text'
                          CHECK (kind IN ('text','business_card','menu_card')),
    ref_id            UUID,              -- kart paylaşımında business_id / menu_id
    body              TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    sender_anonymized BOOLEAN NOT NULL DEFAULT false   -- KVKK: metin kalır, kimlik gider
);

CREATE TABLE conversation_reads (          -- okundu imleci + okunmamış sayısı
    conversation_id UUID NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    reader_id       UUID NOT NULL,
    last_read_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (conversation_id, reader_id)
);

CREATE TABLE business_blocks (             -- engelleme YALNIZ işletme tarafında
    business_id UUID NOT NULL,
    user_id     UUID NOT NULL,
    reason      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (business_id, user_id)
);

CREATE TABLE message_reports (             -- admin moderasyon kuyruğu
    report_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id  UUID NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','reviewed','removed')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

> **business_db'ye eklenen tek alan:** `businesses.messaging_enabled BOOLEAN NOT NULL
> DEFAULT true` — işletme mesajlaşmayı kapatabilsin diye. Ayar profilin parçasıdır,
> bu yüzden business_db'de; engel (`business_blocks`) ise mesaj akışının kuralıdır,
> bu yüzden message_db'de.

#### Faz 12 — grup kararı (`20260926160000_kararlar.sql`)

| Tablo | Anahtar sütunlar | Not |
|-------|------------------|-----|
| `kararlar` | karar_id PK, kuran_id, baslik 1–60, zaman NULL, bitis_at, durum acik·kapandi·iptal, kazanan_business_id NULL, kapandi_at | kuran başına 3 açık karar (repo kuralı) |
| `karar_uyeler` | (karar_id, user_id) PK, oy_verdi_at NULL | kuran dahil 2–8; hiç onay vermese de oy vermiş sayılır |
| `karar_adaylar` | (karar_id, business_id) PK, ekleyen_id | 2–6; business_id cross-DB FK değil |
| `karar_oylar` | (karar_id, business_id, user_id) PK | FK → karar_adaylar; kayıt = "olur" (çoklu onay) |

`messages.kind` CHECK'ine `karar_card` eklendi (`ref_id` = karar_id; yalnız sunucu yazar). Ayrıntı: `faz12.md`.

### ortak referans (read-only, Redis'te kalıcı cache)
```sql
CREATE TABLE cities (
    plate     TEXT PRIMARY KEY,   -- "06", "34", ...
    city_name TEXT NOT NULL       -- 81 il
);

-- İlçeler — cascading (il seçilince o ilin ilçeleri gelir)
CREATE TABLE districts (
    district_id   SERIAL PRIMARY KEY,
    city_plate    TEXT NOT NULL REFERENCES cities(plate),  -- "06"
    district_name TEXT NOT NULL                            -- "Çankaya"
);
CREATE INDEX idx_districts_city ON districts (city_plate);
```
> `cities` + `districts` statik referans veridir → değişmez, çok okunur → **Redis'te uzun/kalıcı cache** + client cache. Endpoint: `GET /geo/cities`, `GET /geo/districts?plate=06` (Business Service, `/geo/*`). `businesses.district` bu ilçe adını tutar; ayrıca haritadan `latitude/longitude` alınır.

---

## 3. v1'deki `calculate` / `classified` Bayrakları Ne Oldu?

- **v1:** her yıldız/yorum bir `calculate`/`classified` bool tutuyor; cronjob `False` olanları topluyordu.
- **v2:**
  - `classified` alanı korunur (yorumun NLP'den geçip geçmediğini gösterir) ama **polling yok** — `comment.created` event'i ile NLP Worker anında işler.
  - Yıldız ortalaması için `calculate` bayrağına **gerek yok**: `star.created` event'i geldiğinde Rating Worker ilgili hedefin ortalamasını **idempotent** biçimde yeniden hesaplar (ör. `SELECT avg(star_value), count(*) FROM business_stars WHERE business_id=...`). Bu, v1'deki artımlı (increment) mantıktan daha basit ve tutarlıdır.

---

## 4. NLP Etiket İndeksleri (labels)

```
0: hijyen        1: kurye          2: kotu_lezzet    3: porsiyon
4: eksik_urun    5: fiyat_problemi 6: genel_olumlu   7: belirsiz
```

`businesses.labels[8]` ve `business_comments.labels[]` bu indekslere göre sayaç/liste tutar.

---

## 5. İlgili Dosyalar
- `[[backend]]` · `[[mobil]]` · `mimari.md` · `legacy_analiz.md` · `RAKIP_ANALIZI.md`
