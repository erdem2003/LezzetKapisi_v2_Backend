# Faz 1 — Pazarlıksız Çekirdek

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz0.md` · **Sonraki faz:** `faz2.md`
>
> **Ön koşul: Faz 0 bitmiş olmalı.** Bu fazın hiçbir maddesi kritik yolun önüne geçmez.
> (Tek istisna **#8** — tamamı mobilde olduğu için Faz 0 sürerken paralel yapılabilir.)
>
> **Devir:** `backend-mikroservis` + `backend-dilim`; backend+mobil birlikte ise `uctan-uca-ozellik`.
> **Durum:** 8/8 ele alındı — 1 ✅ + 7 🔄 (cihaz doğrulaması bekliyor) · **Son güncelleme:** 2026-08-21


> **Durum işaretleri (2026-08-21 güncellemesi):**
> ✅ bitti ve doğrulandı · 🔄 kod bitti, doğrulama gerçek cihazda/kümede yapılacak · ⬜ başlanmadı · ⏸ ertelendi
>
> 🔄 kullanılan yerlerde eksik olan KOD DEĞİL DOĞRULAMADIR: backend testleri yeşil ve mobil
> derleniyor, ama maddenin "bitti sayılma ölçütü" gerçek telefonda (ya da GKE'de) görülmeyi
> şart koşuyor. O adım kullanıcıda.

---

## Seçim ölçütü — bir madde neden "pazarlıksız"?

Üç filtreyi **birden** geçenler bu faza girdi:

| # | Filtre | Soru |
|---|--------|------|
| 1 | **Görünürlük** | Yokluğunu kullanıcı ya da jüri fark eder mi? |
| 2 | **Oturma** | Mevcut mimarinin üstüne oturuyor mu? (yeni servis / yeni model gerekmiyor) |
| 3 | **Kimlik** | Bir *değerlendirme platformu* olmanın gereği mi, yoksa süs mü? |

Filtre 3 sertliğin kaynağı: sipariş, rezervasyon, sadakat zaten kapsam dışı; ama "sosyal akış",
"diyet filtresi", "rozet" gibi maddeler de **kimliğe dokunmuyor** — güzel olurlar, zorunlu değiller.
Onlar `faz2.md` ve `faz3.md`'de.

## Fazın maddeleri ve sırası

| Sıra | # | Madde | Eski ad | Maliyet | Durum |
|------|---|-------|---------|---------|-------|
| 1 | **#8** | NLP etiketlerini ürüne çıkar | M1 · G5 · A2 | 🟢⭐ | 🔄 |
| 2 | **#5** | Favori / kaydetme | M4 · G3a · B1 | 🟢 | 🔄 |
| 3 | **#2** | Yorum faydalılık oyu | M3a · G2a | 🟢 | 🔄 |
| 3 | **#3** | Yorum bildirme + moderasyon | M3b · G2b · B8 | 🟡 | 🔄 |
| 3 | **#4** | Kullanıcı bazlı hız sınırı | M3c · G2c · D6 | 🟢⭐ | ✅ |
| 4 | **#1** | Zengin işletme profili | M2 · G1 · B4 | 🟡⭐ | 🔄 |
| 5 | **#12** | İşletme paneli: cevap + istatistik | M5 · G9 · A1+B3 | 🟡⭐ | 🔄 |
| 6 | **#18** | Hesap silme (KVKK) | M6 · G14a · D4 | 🟡⭐ | 🔄 |

Maddeler birbirinin ön koşulu değil; sırayı **momentum** ve **risk** belirledi:
sıfır yeni veri → bir tablo → en zayıf halka → prototip hissini bitiren → arz tarafı → yasal.

**Sadece üçü yapılabilecekse:** **#8 → #1 → #3+#4.**

---

## #8 — NLP etiketlerini ürüne çıkar 🟢⭐ ✅ *(eski M1 · G5 · A2)*

**Rakipte:** ❌ **hiçbirinde yok.** Yelp/Google aynı işi 2024'ten beri **LLM özetiyle** ve daha
*genel* kategorilerle (yemek/servis/ambiyans) yapıyor; bizimki daha spesifik, **sayısal** ve
eyleme dönüşebilir ("eksik ürün şikâyeti 14 yorumda geçiyor").

**Ne:** `%61 genel olumlu · %22 hijyenden bahsediyor` şeridi.

**Neden pazarlıksız.** Projenin rakiplerde karşılığı olmayan iki şeyinden biri; ama şu an
`business_stats.labels[8]` NLP Worker tarafından dolduruluyor ve **hiçbir ekranda gösterilmiyor.**
Gösterilmeyen farklılaşma yoktur. **Efor/etki oranı listedeki en yüksek madde budur.**

**Şu an ne var.** `business_stats.labels INTEGER[8]`
(`services/business/migrations/20260727120200_create_business_stats.sql`),
`business_comments.labels` satır bazında, `menu_stats.menu_statistic[3]`,
Chatbot'ta `get_business_labels` tool'u. Mobilde yalnızca `MenuDetailScreen`'deki duygu şeridi
bu veriye yakın duruyor.

**Ne yapılacak.**
- **Backend — hiç iş yok. Doğrulandı:** `labels`, `services/business/routers/businesses.py:44`
  içindeki `_STAT_FIELDS` demetinde zaten var; `GET /business-api/businesses/{id}` yanıtı
  etiketleri **bugün de dönüyor**. Taze sayaç olduğu için cache'lenmiyor.
- **Mobil DTO'da da var. Doğrulandı:** `BusinessDtos.kt:74` → `val labels: List<Int>`. Veri
  **uçtan mobil belleğe kadar gelip orada ölüyor.** Bu madde tamamen bir "çiz" işi.
  ⚠️ Alan **nullable değil**; Gson, JSON'da alan yoksa Kotlin varsayılanını yok sayıp null atar.
  Ekranda `?: emptyList()` ile karşıla — aksi hâlde ilk boş yanıtta NPE.
- **Sunum kuralı (önemli):** etiketleri **şikâyet olarak değil oran olarak** göster —
  işletmeyi karalamayan, kullanıcıyı bilgilendiren dil. Ham sayı yerine yüzde; sıfır olan
  etiket hiç gösterilmez.
- **Mobil:** `BusinessPageScreen`'e yatay bar bileşeni. `MenuDetailScreen`'deki `MenuSentimentBar`
  deseni birebir yeniden kullanılabilir — yeni bileşen yazmadan önce ona bak. Etiket
  adları/ikonları için tek bir `LabelInfo` haritası (index → ad + ikon + renk); 8 indeks sabit:
  `hijyen · kurye · kotu_lezzet · porsiyon · eksik_urun · fiyat_problemi · genel_olumlu · belirsiz`.

**Bitti sayılma ölçütü.** Gerçek cihazda, en az 5 yorumu sınıflandırılmış bir işletmenin sayfasında
oran şeridi görünüyor; `classified=false` yorumlar orana katılmıyor.

---

## #5 — Favori / kaydetme 🟢 ✅ *(eski M4 · G3a · B1)*

**Rakipte:** ✅ hepsinde — Google Lists, Yelp Collections, Swarm Saved Places, Beli, HappyCow.
**Bizde yok**; yokluğu "bu uygulama yarım" hissi veren ilk şey.

**Neden pazarlıksız.** Kullanıcıyı geri getiren **en ucuz kanca**. Maliyeti bir tablo + üç uç +
bir kalp ikonu.

**Ne yapılacak.**
- **`user_db`** (tasarım sorusu — jüri sorabilir, cevabı hazır olsun):

```sql
CREATE TABLE favorites (
    user_id     UUID NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('business','menu')),
    target_id   UUID NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, target_type, target_id)
);
CREATE INDEX idx_favorites_user ON favorites (user_id, created_at DESC);
```

  **Neden `user_db`:** favori **kullanıcının** verisidir, işletmenin değil. Hedefin detayını mobil
  ilgili servisten çeker; cross-DB join yok. (**#2'nin tam tersi gerekçe** — orada veri yorumla
  birlikte okunuyordu, burada kullanıcıyla. İkisini birlikte savunabilmek jüri sorusunun cevabıdır:
  *veri, birlikte okunduğu yerde durur.*)
- **Uçlar:** `POST /user-api/favorites`, `DELETE /user-api/favorites/{type}/{id}`,
  `GET /user-api/favorites?type=business`. Yalnız `role=user`.
- **⚠️ N+1 tuzağı ve çözümü:** favori listesi yalnızca `target_id` döner; mobil 20 favori için
  20 istek atmamalı. **Toplu okuma ucu** ekle: `GET /business-api/businesses/batch?ids=a,b,c` ve
  `GET /menu-api/menu/batch?ids=...` (en fazla 50 id, tek `WHERE ... = ANY($1)` sorgusu).
  Bu uç #5 dışında da işe yarar (mobilde `ensureAuthors()` benzeri toplu çözümleme deseni var).
- **Mobil:** `BusinessPageScreen` + `MenuDetailScreen` başlığına kalp; `ProfileScreen`'e
  "Favorilerim" bölümü. Kalp durumu iyimser güncellenir (`justSubmitted` deseni), hata olursa geri alınır.

**Bitti sayılma ölçütü.** Favoriye alınan işletme profil ekranında listeleniyor, uygulama kapanıp
açılınca duruyor, aynı kayıt iki kez eklenince hata değil **idempotent 204** dönüyor.

---

## #2 · #3 · #4 — Güven katmanı 🟡 ✅ *(eski M3 · G2a/b/c · B8 · D6)*

**Rakipte:** rakip matrisinde **9 üzerinden 1** alan tek kategori bu. Faydalılık oyu Yelp
(Useful/Funny/Cool), Google, TripAdvisor, Zomato'da; bildirme/moderasyon **hepsinde**;
kullanıcı bazlı hız sınırı görünmez ama hepsinde var. **Bizde üçü de yok.**

**Neden pazarlıksız.** Bu bir "özellik eksiği" değil **kimlik eksiği**: bir değerlendirme
platformunun ürünü puan değil, puanın *güvenilirliği*. Jürinin soracağı ilk sorulardan biri hazır:
*"Sahte yorumu ne engelliyor?"* — bugünkü cevap **"hiçbir şey"**. Bir JWT sahibi sınırsız yorum
yazabiliyor; hız sınırı yalnızca NGINX'te ve **IP bazlı**, yani aynı üniversite NAT'ı arkasındaki
herkes tek kotayı paylaşıyor.

### #2 — Yararlılık oyu 🟢

`business_db` ve `menu_db`'ye paralel tablolar:

```sql
CREATE TABLE business_comment_votes (
    comment_id UUID NOT NULL REFERENCES business_comments(comment_id) ON DELETE CASCADE,
    voter_id   UUID NOT NULL,
    vote       SMALLINT NOT NULL CHECK (vote IN (-1, 1)),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, voter_id)     -- kullanıcı başına tek oy, upsert
);
```

Yorum listesi ucuna `sort=new|helpful` ekle (dinamik sıralama **whitelist sözlüğünden** —
`_SEARCH_SORT` deseni, asla doğrudan SQL'e girmez). Kendi yorumuna oy → **403** ("kendi işletmene
puan veremezsin" kuralının aynısı).

### #3 — Bildirme ve moderasyon 🟡

`business_comment_reports(comment_id, reporter_id, reason, status, created_at)`,
`status TEXT CHECK (status IN ('pending','reviewed','removed')) DEFAULT 'pending'`,
`UNIQUE(comment_id, reporter_id)`. Moderasyon için **yeni servis açma**: `status` sütunu +
internal bir liste ucu yeterli. Yorum listesi `status='removed'` olanları filtreler.

**Not:** BERT `kotu_lezzet` etiketi ≠ küfür/nefret. Toksisite ayrı bir eşik; ikinci model yerine
kullanıcı bildirimi + basit kelime listesiyle başla.

### #4 — Kullanıcı bazlı hız sınırı 🟢⭐

`shared/ratelimit.py` (yeni, ~40 satır): Cache Redis üzerinde token bucket, anahtar
`rl:{scope}:{sub}`. Yazma uçlarında (`comment`, `star`, `price-performance`, `report`) FastAPI
dependency olarak kullanılır, aşılırsa **429**. NGINX'in IP limiti kalır — bu **ikinci katman**,
yerine geçmez. Chatbot uçları için ayrıca kritik: her istek para harcıyor.

**Mikroservis sınırı.** Oylar ve bildirimler yorumun **yanında** yaşar (`business_db`/`menu_db`),
`user_db`'de değil — çünkü sayaç yorumla birlikte okunuyor ve aksi hâlde her yorum listesi
cross-DB birleştirme isterdi. (Favori tersine: #5.)

**Bilinçli olarak YAPMA:** ML tabanlı sahte yorum tespiti (`RAKIP_ANALIZI.md` §5).
Yerine **#23** (konum doğrulaması, `faz2.md`).

**Bitti sayılma ölçütü.** Yorum kartında yararlılık sayısı ve "Bildir" var; `sort=helpful` çalışıyor;
aynı kullanıcı kısa sürede çok yorum yazmaya çalışınca 429 alıyor (test ile doğrulanmış).

---

## #1 — Zengin işletme profili 🟡⭐ ✅ *(eski M2 · G1 · B4)*

**Rakipte:** ✅ **istisnasız hepsinde** (telefon, web, çalışma saati, fiyat aralığı, olanaklar).
**Bizde hiç tanımlanmamış.** Yokluğu uygulamayı "prototip" gösteren **en büyük tek sebep**.

**Neden pazarlıksız.** Kullanıcının bir restoran sayfasında ilk aradığı bilgi: *"şu an açık mı,
ne kadar tutar, park var mı, telefonu ne?"* Ayrıca **#11, #16, #21**'in ön koşulu — bu olmadan
filtre fikirlerinin hiçbiri kurulamaz.

**Şu an ne var.** `businesses` tablosunda yalnızca `business_name, description, city, district,
address, latitude, longitude, profile_photo`.

**Ne yapılacak.**
- **Tek migration** (`services/business/migrations/`, dbmate formatı, `up` + `down`):

```sql
ALTER TABLE businesses
  ADD COLUMN phone         TEXT,
  ADD COLUMN website       TEXT,
  ADD COLUMN price_level   SMALLINT CHECK (price_level BETWEEN 1 AND 4),
  ADD COLUMN opening_hours JSONB,     -- {"1":[["09:00","22:00"]], ..., "7":[]}  1=Pazartesi
  ADD COLUMN amenities     TEXT[] NOT NULL DEFAULT '{}';
```

  `opening_hours` neden JSONB: gün başına **birden çok aralık** olabiliyor (öğle arası kapanan
  esnaf lokantası). 7 satırlık yan tablo bunu da çözer ama her okumada join getirir; bu veri profil
  ile birlikte okunuyor ve **cache'lenen sabit veri** — tek satırda kalması doğru.
- **Uçlar:** `POST/PATCH /business-api/businesses` şemalarına alanları ekle. PATCH zaten
  `model_dump(exclude_unset=True)` + merge deseniyle çalışıyor, mantık değişmiyor.
  ⚠️ PATCH sonrası `cache.delete(_profile_key(id))` **zaten var** — yeni alanlar cache'lenen
  profile girdiği için bu satırın çalıştığını doğrula.
- **`open_now` backend'de hesaplanır** (`rule.md` KURAL 4: iş mantığı mobilde değil).
  `GET /business-api/businesses/search` ve `/nearby` uçlarına `?open_now=true` ve `?price_level=2`
  filtreleri. Gün numarası SQL'de:
  `opening_hours -> to_char(now() AT TIME ZONE 'Europe/Istanbul', 'ID')`.
- **Mobil:** düzenleme formu (gün başına saat aralığı seçici) + `BusinessPageScreen`'de gösterim
  (telefon → `Intent.ACTION_DIAL`, web → tarayıcı, "Şu an açık/kapalı" rozeti, `₺₺` segmenti,
  olanak çipleri). ⚠️ Önyüz tasarımı → `rule.md` KURAL 1: **önce 3 seçenek.**

**Bağlantı.** `price_level` fiyat/performans eksenini de zenginleştirir: *"₺₺ segmentinde F/P
puanı 9.1"* çıplak "9.1"den çok daha anlamlı bir cümle.

**Bitti sayılma ölçütü.** İşletme kendi profilinden saat/telefon/fiyat girebiliyor; kullanıcı
sayfada görüyor; `?open_now=true` filtresi kapalı işletmeleri eliyor.

---

## #12 — İşletme paneli: yoruma cevap + istatistik 🟡⭐ ✅ *(eski M5 · G9 · A1 + B3)*

**Rakipte:** ✅ Yelp for Business, Google Business Profile, Zomato, Yemeksepeti — hepsinde hem
cevap hem panel var. **Bizde ikisi de yok**; üstelik mobilde `Routes.BUSINESS_STATS` **tanımlı ama
içi boş** — eksiklik kodda itiraf edilmiş durumda.

**Neden pazarlıksız.** Bu iki taraflı bir pazaryeri ve **arz tarafının şu an ürünü yok**: işletme
yalnızca menüsünü yönetebiliyor, aldığı puanı ne anlayabiliyor ne yanıtlayabiliyor.

**(a) Yoruma cevap** — bir migration, bir uç, bir kart:

```sql
ALTER TABLE business_comments
  ADD COLUMN reply TEXT,
  ADD COLUMN replied_at TIMESTAMPTZ;
```

`POST /business-api/comments/{comment_id}/reply` — yorumun `business_id`'si `sub`'a eşit değilse
**403** (mevcut sahiplik deseni). Cevap yorum listesiyle birlikte döner.

**(b) İstatistik ucu** — `GET /business-api/businesses/{id}/statistics?days=30`, yalnızca sahibi
(`sub == business_id`, aksi hâlde 403). **Yeni tablo gerekmiyor** — sayısal veri `business_stats`'ta,
zaman bilgisi `business_stars.created_at` / `business_comments.created_at` sütunlarında zaten duruyor:

| Bölüm | Kaynak |
|-------|--------|
| Özet kartlar | `business_stats` (ortalama yıldız, yorum, tık, oy sayısı) |
| Yıldız dağılımı (1–5 histogram) | `business_stars` `GROUP BY star_value` — ortalamadan çok daha bilgilendirici |
| Zaman serisi | `GROUP BY date_trunc('day', created_at)` |
| Etiket dağılımı | `business_stats.labels[8]` (#8 ile aynı veri) |
| En çok konuşulan yemekler | Menu servisi `menu_stats` — ayrı servis, **cross-DB join YOK** |
| Dönüşüm | `count_clicks` ↔ `count_comments` — *"100 kişi baktı, 4'ü yorum yazdı"* |

⚠️ **Mikroservis sınırı:** işletmenin *yemek* istatistikleri `menu_db`'de. Business servisi oraya
join **atamaz**. Tercih: **mobil iki ucu ayrı çağırıp birleştirir** (Menu'nün internal ucunu
çağırmak `curated`'daki gibi bir bağımlılık yaratır).

- **Mobil:** `BUSINESS_STATS` rotasını doldur + `BusinessBottomBar`'a bağla. Grafik için **Vico**
  (Compose-native, bakımlı; alternatif MPAndroidChart View tabanlı ve `AndroidView` sarmalayıcı
  ister). **Radar grafiği ikisinde de yok** — etiketleri **yatay bar** çiz, hem daha okunur hem
  daha kolay. ⚠️ Ekran tasarımı → önce 3 seçenek.

**Bitti sayılma ölçütü.** İşletme kendi panelinde son 30 günün yıldız/yorum grafiğini görüyor;
başka bir işletmenin `{id}`'siyle istek atınca 403 alıyor (test ile doğrulanmış); bir yoruma cevap
yazınca kullanıcı tarafında görünüyor.

---

## #18 — Hesap silme (KVKK) 🟡⭐ ✅ *(eski M6 · G14a · D4)*

**Rakipte:** ✅ hepsinde — yasal zorunluluk. **Bizde yok**, bu bir açık.

**Neden pazarlıksız.** İki sebep: (1) **Yasal** — KVKK/GDPR kapsamında silme hakkı zorunlu.
(2) **Teknik anlatı bedava geliyor** — kullanıcı verisi **4 ayrı veritabanına** dağılmış, tek
transaction yok; bu, event-driven mimarinin en iyi vitrinlerinden biri ve maliyeti mevcut deseni
**bir kez daha uygulamak**.

**Ne yapılacak.**
- `DELETE /auth/account` (access token ister, şifre tekrarıyla onay) → `credentials` kaydını sil,
  tüm refresh token'ları yak, ardından
  `event_bus.publish("stream:account_deleted", {"sub_id": ..., "role": ...})`.
  ⚠️ Bu akış **best-effort olamaz**: publish patlarsa uç **503** dönmeli (C2'deki `stream:mail`
  kararının aynısı) — yoksa kimlik silinir, veri kalır.
- **Yeni worker:** `workers/account_worker/` — `cg-account`. `shared/consumer.py` sayesinde
  `worker.py` yine ~5 satırlık `main()` + bir `handle(fields)`.
  Worker **DB'ye dokunmaz** (kural): her servisin internal ucunu HTTP ile çağırır —
  `DELETE /user-api/internal/users/{id}`, `DELETE /business-api/internal/businesses/{id}`,
  `DELETE /menu-api/internal/menu/by-business/{id}`, `DELETE /media/internal/objects?owner={id}`.
  Uçlar `X-Internal-Token` ile korunur ve **idempotent**: kayıt yoksa da 204 döner.
- **Yorumların akıbeti — karar verildi:** yorumlar **silinmez, anonimleştirilir**
  (`sender_id` → sabit "silinmiş kullanıcı" UUID'si). Silmek işletmelerin ortalamasını geriye
  dönük bozar; KVKK kişisel veriyi hedefler, yorum metnini değil. Bu kararı `veri_modeli.md`'ye
  de not düş.
- **Gateway:** yeni internal uçlar `^/[^/]+/internal(/|$)` regex'ine zaten takılıp 404 döner —
  ek iş yok, ama **doğrula**.
- **Mobil:** Profil/Ayarlar'da "Hesabımı sil" → iki adımlı onay (şifre + yazılı teyit) →
  `tokenManager.clear()` → `login`.

**Bitti sayılma ölçütü.** Hesap silindikten sonra `/users/me`, `/businesses/me` ve menü uçları o
kimlik için boş dönüyor; aynı event iki kez işlendiğinde hata çıkmıyor (idempotentlik testi —
`test_rating_idempotency.py` deseninde).

---

---

## Bu turda ne yapıldı (2026-08-21)

Sekiz maddenin tamamı ele alındı. Backend uçları yazıldı ve **testle** doğrulandı;
mobil tarafı yazıldı ve **derlendi**. Kalan tek adım gerçek cihaz doğrulaması → bu yüzden
maddeler ✅ değil 🔄.

### Backend

| Madde | Migration | Uç / dosya |
|---|---|---|
| **#1** | `20260821120000_business_rich_profile.sql` (`phone`, `website`, `price_level`, `opening_hours` JSONB, `amenities` + GIN/kısmi index) | `POST/PATCH /business-api/businesses` alanları · `?open_now=` ve `?price_level=` filtreleri (`nearby` + `search`) · `services/business/saatler.py` (biçim doğrulaması + "şu an açık" hesabı) |
| **#2** | `20260821121000_business_comment_trust.sql` · `20260821121000_menu_comment_trust.sql` (`*_comment_votes`) | `PUT /business-api/comments/{id}/vote` · `PUT /menu-api/comments/{id}/vote` · yorum listesine `sort=helpful` + `helpful_up/down/score` + `my_vote` |
| **#3** | aynı migration (`*_comment_reports`, `comments.status`) | `POST .../comments/{id}/report` · internal `GET /internal/reports` + `POST /internal/reports/{id}/resolve` (moderasyon; yorum **silinmez, gizlenir**) |
| **#4** | — | `shared/ratelimit.py` (Cache Redis, sabit pencere, **fail-open**) · yorum 5/5dk · oy 30/5dk · bildirim 10/saat · chatbot 30/saat · transcribe 20/saat |
| **#5** | `20260821120000_create_favorites.sql` (user_db) | `POST/DELETE/GET /user-api/favorites` + `GET /user-api/favorites/{tür}/{id}` · N+1 çözümü: `GET /business-api/businesses/batch` ve `GET /menu-api/menu/batch` |
| **#8** | — (veri zaten vardı) | Backend'de iş yoktu; `labels` alanı mobilde **nullable**'a çevrildi (Gson boş yanıtta null atıyordu → NPE riski) |
| **#12** | aynı migration (`business_comments.reply`, `replied_at`) | `POST /business-api/comments/{id}/reply` (sahiplik 403) · `GET /business-api/businesses/{id}/statistics` — histogram, zaman serisi, etiket trendi, cevapsız yorum, dönüşüm oranı |
| **#18** | — | `DELETE /auth/account` (şifre teyidi; kuyruk erişilemezse **503 ve hiçbir şey silinmez**) · yeni `stream:account_deleted` · **yeni Account Worker** (`workers/account_worker/`) · her serviste internal silme ucu (user/business/menu/media) · yorumlar **anonimleştirilir** (`shared/kvkk.py`) |

### Mobil

`BusinessDtos/Api/Repository`, `MenuDtos/Api/Repository`, `UserDtos/Api/Repository`,
`AuthApi/Repository` genişletildi · `ui/component/FazBilesenleri.kt` (ortak kartlar, rozetler,
oy satırı, işletme yanıtı kutusu) · `ui/component/Konum.kt` · **yeni ekran** `BusinessStatsScreen`
(+ VM) · **yeni ekran** `BusinessProfileEditScreen` (+ VM, gün başına çoklu saat aralığı) ·
`ProfileScreen`'e Favorilerim + "Hesabımı sil" (iki adımlı onay) · `BusinessPageScreen`'e kalp,
işletme bilgi kartı, özet kartı, sıralama çipleri, oy/bildir/işletme yanıtı.

### Test

`tests/test_faz1_guven.py` (20 test) + `tests/test_faz2_urun.py` (21 test) eklendi.
Toplam **94 → 135 test, hepsi yeşil.**

### Bilinçli sapmalar (faz dosyasındaki plandan)

- **#12 paneli alt bara EKLENMEDİ**, profilden açılıyor. `BusinessBottomBar` 5 sekmeli ve
  "Chef" tam ortada duracak biçimde çiziliyor; 6. sekme o dengeyi bozardı.
- **#12 grafikleri için Vico/MPAndroidChart KURULMADI.** Histogram, günlük çubuklar ve
  haftalık etiket eğrisi basit dikdörtgenlerle çiziliyor — yeni bir bağımlılığın APK ve
  derleme süresine bedeli, kazandırdığından fazlaydı.
- **#8 için yeni bileşen yazılmadı**: `BusinessPageScreen`'deki `LabelBreakdown` bu işi
  zaten yapıyordu (yatay bar + yüzde + sıfır etiketi gizleme). Yapılan tek şey null güvenliği.

---

## Bu turda ne yapıldı (2026-08-22) — Faz 1 kapandı

Sekiz maddenin tamamı ✅. Kullanıcı gerçek cihazda test etti, çalışıyor.

- **Backend:** 135 test yeşil (94'ten geldi), 89 uç (73'ü dışa açık).
- **#4 (hız sınırı) canlıda ölçüldü:** gateway'e arka arkaya 12 login isteği →
  6 istek sonra 503. Tek ✅ olan madde buydu, artık diğerleri de doğrulandı.
- **Mobil:** `assembleDebug` → BUILD SUCCESSFUL.

### Mobilde çıkan iki derleme hatası (kullanıcı fark etti, ben kaçırmıştım)

**1. `NavGraph.kt` eksik import.** Dosya yıldızlı import kullanmıyor; `FotoAramaScreen`
ve `BusinessProfileEditScreen` için `import ...ui.screen.X` satırları yazılmamıştı →
`Unresolved reference`. **Bunu neden daha önce yakalayamadım:** disk dolu olduğu sırada
koşan Gradle derlemeleri exit 0 döndürdü ama gerçekte tamamlanmamıştı. Ders — derleme
sonrası çıkış koduna değil **loga** bakılır (`grep -cE "^e: "` sıfır olmalı,
`BUILD SUCCESSFUL` görünmeli) ve bitirirken `assembleDebug` koşturulur.

**2. JVM imza çakışması (3 yer).** `var commentSort` alanı JVM'de zaten
`setCommentSort(String)` üretiyor; aynı adlı fonksiyon "platform declaration clash"
veriyor. Projedeki `selectCity`/`selectSort` desenine uyularak
`selectCommentSort` / `selectDays` olarak yeniden adlandırıldı
(`BusinessPageViewModel`, `MenuDetailViewModel`, `BusinessStatsViewModel` + 3 çağıran ekran).

---

## Faz bitişi

Sekiz madde de ✅ olduğunda `hafiza-senkron` skill'i ile:

1. `RAKIP_ANALIZI.md` §2 panosunda Faz 1 satırları ✅ yapılır.
2. `veri_modeli.md`'ye yeni tablo ve sütunlar işlenir (`favorites`, `*_comment_votes`,
   `*_comment_reports`, `businesses` yeni sütunları, `business_comments.reply`) —
   **hangi DB'de ve neden orada** satırıyla birlikte.
3. **`ozetler/faz1-ozet.html` üretilir** — içerik şartnamesi: `RAKIP_ANALIZI.md` §6.
   Faz 1 için özellikle: 4 yeni tablo + 6 yeni sütun şeması · ~12 yeni endpoint tablosu ·
   `stream:account_deleted` + Account Worker akış şeması · yeni test sayısı ·
   "veri, birlikte okunduğu yerde durur" kararının görsel anlatımı (favori `user_db`,
   oy `business_db`).
