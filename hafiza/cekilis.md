# #51 — İşletme Çekilişi · Tasarım Dokümanı

> Bir işletme kendi menüsünden bir ürünü N kişiye çekilişle verir ("5 kişiye kek").
> Kazananlar **kanıtlanabilir biçimde adil** bir çekilişle seçilir. Kupon, işletmenin
> masasındaki QR (#47) okutularak kullanılır.
>
> **Hiç para akmaz.** İşletme kendi ürününü pazarlama amacıyla verir.
>
> **Durum:** **kodlandı** (dilim A·B·C·D tamam, bkz. §9). Karar tarihi: 2026-08-23.
> **Bu doküman ne değil:** uygulama planı değil — *neden böyle* dokümanı.

---

## 0. Bu fikir nereden geldi (ve neyin yerine geçti)

İlk tasarım **"Askıda Yemek"**ti: bir hayırsever bir işletmede N kişiye yemek ısmarlar,
platform %10 komisyon alır. O tasarım yazıldı ve sonra **terk edildi**. Sebebi teknik değildi:

- Üçüncü tarafa para dağıtmak Türkiye'de **6493 sayılı Kanun** kapsamında ödeme hizmetidir;
  TCMB lisansı ya da lisanslı bir PSP'nin pazaryeri ürünü gerekir.
- Pazaryeri modelinde her işletmenin **vergi numarasıyla alt üye işyeri** olarak onboard
  edilmesi gerekir — bir bitirme projesinde sahte restoran kaydı açılamaz.
- Kullanıcının kararı: *"gerçekten bir ödeme altyapısı kuramayacaksam hiç yapmayayım."*

**Yerine geçen fikir daha iyi — üç sebeple:**

**1. Tavuk-yumurta problemi çözülüyor.** Askıda versiyonunun sessiz kusuru şuydu: bir
*değerlendirme* uygulamasında tanımadığı birine kim yemek ısmarlar? Cevap belirsizdi.
İşletme versiyonunda motivasyon somut (**pazarlama**) ve döngü kendini besliyor:

```
işletme müşteri çekmek için çekiliş açar
    → kazananlar FİZİKSEL OLARAK gelir
    → check-in olur
    → DOĞRULANMIŞ puan/yorum üretilir
    → platformun çekirdek değeri (güvenilir puan) güçlenir
    → işletme daha görünür olur
```

Bu, `RAKIP_ANALIZI.md`'nin `#9 sosyal grafik`'i reddederken not ettiği **soğuk başlangıç**
sorununa da doğrudan çare.

**2. Commit-reveal burada gerçekten bir şey kanıtlıyor.** Askıda versiyonunda tohumu tutan
platform, aynı zamanda çekilişi yapan taraftı — "platform kendini kayırabilir" itirazı havada
kalıyordu. Burada **çıkarı olan taraf (işletme) ile tohumu tutan taraf (platform) ayrı**.
İşletme kendi tanıdığını kazandıramaz, çünkü tohuma erişimi yok.

**3. `RAKIP_ANALIZI.md` §5 artık ihlal edilmiyor.** "Sipariş / ödeme kapsam dışı" kararı
duruyor ve bu özellik onu **delmiyor** — para yok. Askıda için yapılan kapsam revizyonları
geri alındı.

---

## 1. Kullanıcı akışı

```
İŞLETME                        SİSTEM                          KULLANICI
───────                        ──────                          ─────────
menüden ürün + adet seç
katılım süresi belirle
    │
    ├────────────────────►  tohum üret, TAAHHÜDÜ YAYINLA
    │                       (katılım açılmadan önce)
    │                              │
    │                              ├──── bildirim ──────────►  yakınındaki çekilişi gör
    │                              │◄─── katıl ──────────────  (sunucu mesafeyi ölçer)
    │                              │
    │                       katılım penceresi kapandı
    │                       ÇEKİLİŞ + TOHUMU AÇIKLA
    │                              │
    │                              ├──── "kazandın" ────────►  kupon
    │                              │◄─── masadaki QR'ı okut ─  dükkânda
    │                       kupon kullanıldı
    │                       → ziyaret PROMOSYON işaretlenir
    ◄── kazananı gör               │
                                   └──── yazılan puan ORTALAMAYA SAYILMAZ (§4)
```

---

## 2. Mimari karar: **yeni servis DEĞİL** — business-service genişletmesi

Askıda tasarımı "yeni servis" demişti. O karar **bu tasarım için geçersiz**, çünkü
belirleyici gerekçesi ortadan kalktı.

### 2.1 Eski gerekçelerin dördü de buharlaşıyor

| Askıda'daki gerekçe | Bu tasarımda durumu |
|---|---|
| **KVKK: mali kayıt silinmemeli, ama `delete_business_data` `check_ins`'i siliyor** | ❌ **Mali kayıt yok.** Bedava ürün kuponu, `campaigns` ile aynı cinsten **promosyon verisi** — o da zaten `business_db`'de ve işletmeyle CASCADE gidiyor |
| PSP anahtarlarının izolasyonu | ❌ PSP yok |
| Dışa açık webhook ucu | ❌ Webhook yok |
| Yeni varlıklara sahip | ⚠️ Doğru ama yetersiz — `campaigns` da yeni bir varlıktı, yeni **tablo** olarak eklendi, yeni servis değil |

### 2.2 Ters yönde iki güçlü argüman

**a) Kupon kullanımı tek transaction olmalı.** Kupon kullanımı üç şey yapar: QR imzasını
doğrula → PostGIS ile mesafe ölç (`businesses.location`) → kuponu işaretle. **Üçü de
`business_db`'de.** Ayrı servis, bunu kullanıcının yüzüne bakan bir işlemde senkron iç HTTP
çağrısına çevirirdi — daha yavaş, daha kırılgan, sıfır kazanç.

**b) Promosyon bayrağı çekirdek tablolara yazıyor.** §4'teki manipülasyon koruması
`check_ins`, `business_stars` ve `business_comments` tablolarına sütun ekliyor ve
`recompute_stats`'i değiştiriyor — üçü de `businesses_repo.py`'de. Ayrı serviste bu,
"şu check-in'i promosyon işaretle" diye iç çağrı demekti.

### 2.3 Projenin kendi sicili

Kafka, Istio ve Notification Service **"gereksiz"** diye reddedilmiş (`RAKIP_ANALIZI.md` §5).
**Gereksiz servis eklemek kötü mikroservis pratiğidir**, iyi değil.

**Dağıtık bileşen yine var:** çekiliş zamana bağlı olduğu için yeni bir `cekilis-worker`
gerekiyor (§6.3).

### 2.4 Yerleşim (mevcut desenlere birebir uyar)

| Parça | Yer | Neden |
|---|---|---|
| Repository | **yeni** `services/business/repository/cekilis_repo.py` | `campaigns_repo.py` deseninin aynısı: `DB` tip alias'ı, saf asyncpg, router'da SQL yok |
| Router | **yeni** `services/business/routers/cekilis.py` (`prefix="/business-api"`) | `businesses.py` zaten **1389 satır**; oraya 200 satır daha koymak yönetilemez. `main.py` zaten iki router include ediyor |
| Tablolar | **yeni migration** | `campaigns.sql` deseni: gerekçe yorumu + `migrate:up`/`migrate:down` (down **zorunlu** — 16/16 migration'da var) |
| Zamanlayıcı | **yeni** `workers/cekilis_worker/` | Worker DB'ye dokunmaz, iç uca POST atar (`rating_worker` deseni) |

---

## 3. Veri modeli (`business_db`)

### Yeni tablolar

| Tablo | Rol | Kritik kısıt |
|---|---|---|
| `cekilisler` | çekilişin kendisi + taahhüt | `business_id` FK CASCADE · `taahhut CHAR(64)` · `seed_aciklandi` NULL'lanabilir |
| `cekilis_gizli` | çekiliş tohumu (`seed BYTEA`) | **ayrı tablo** — `SELECT *` ile sızmasın, ayrıca yetkilendirilebilsin |
| `cekilis_katilimlar` | katılımlar | **`PRIMARY KEY (cekilis_id, user_id)`** → tek katılım garantisi |
| `cekilis_kuponlar` | kazanılan kuponlar | `UNIQUE (cekilis_id, user_id)` · `gecerli_bitis` donmuş |

`cekilisler` tablosunun önemli alanları:

| Alan | Not |
|---|---|
| `menu_id` | menu_db'de — **cross-DB FK yok** (ev kuralı) |
| `odul_adi` | **snapshot** — işletme ürün adını değiştirebilir |
| `odul_adet` | `CHECK (> 0)` — kaç kişi kazanacak |
| `durum` | `katilima_acik` → `cekildi` **ya da** `iptal` (ikisi de terminal). ⚠️ Bu doküman bir ara `tamamlandi` diye dördüncü bir durumdan söz ediyordu — şemaya **hiç girmedi**, CHECK üç değerli: `CHECK (durum IN ('katilima_acik','cekildi','iptal'))` |
| `katilim_bitis` | çekilişin çekileceği an |
| `kupon_gecerlilik_gun` | **donmuş** |
| `katilim_yaricap_m` | **donmuş** |

### Mevcut tablolara ALTER (§4'ün gereği)

```sql
ALTER TABLE check_ins         ADD COLUMN promosyon          BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_stars    ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE business_comments ADD COLUMN promosyon_ziyareti BOOLEAN NOT NULL DEFAULT false;
```

### Snapshot ve donmuş değer kuralı

`odul_adi` kopyalanır; `katilim_yaricap_m` ve `kupon_gecerlilik_gun` **satırda donar**.
Bu, `check_ins` tablosundaki `usable_from`/`expires_at` deseninin birebir aynısı: ayar
değişince geçmiş kayıtların anlamı geriye dönük değişmemeli.

---

## 4. Manipülasyon koruması — bu özelliğin en kritik parçası

### 4.1 Sorun

Bu bir **değerlendirme platformu** ve işletmelere *"kullanıcıya bedava ürün verme"* aracı
veriyoruz. Bu doğrudan bir yorum manipülasyonu vektörü:

- **Açık hâli:** *"Kazandın, ama 5 yıldız verirsen ürünü veririm."*
- **İnce hâli:** kazanan kişi minnet duygusuyla zaten yüksek puan verir (bilinçsiz taraflılık)

Bugün de bir işletme bedava yemek verip yorum isteyebilir — ama biz bunu **sistemleştirirsek**
sorumluluğu üstlenmiş oluruz. Projenin çekirdek iddiası "dürüst puan" olduğu için bu,
özelliğin en ciddi tasarım sorunudur.

### 4.2 Çözüm

Kupon kullanımıyla açılan check-in `promosyon = true` işaretlenir. **O ziyaret penceresinde**
yazılan puan/yorum `promosyon_ziyareti = true` alır ve `recompute_stats` bunları
**hem `average_star` hem `average_star_verified` hesabından dışlar.**

| Ne olur | Ne olmaz |
|---|---|
| Yorum **görünür** kalır | Puan **hiçbir ortalamayı** etkilemez |
| Arayüzde "çekiliş ziyareti" rozeti | İşletme bedava ürünle puan **satın alamaz** |

Bu, mevcut *"doğrulanmamış yorumlar görünür ama ortalamayı etkilemez"* kuralının ve
`display_star_source` şeffaflık deseninin aynısı — yeni bir felsefe değil.

### 4.3 Taint kalıcı değil — zaman sınırı var

Damga yalnızca **kupon kullanımının açtığı ziyaret penceresiyle** (24 saat) sınırlıdır.
Kullanıcı üç hafta sonra parasını verip yediği yemek için normal check-in yapıp **temiz**
yorum yazabilir. Bir kez çekiliş kazanmak, kişiyi kalıcı olarak "puan veremez" hâline
getirmez — bu haksız olurdu.

### 4.4 Uygulama notu

`recompute_stats` **idempotent ve baştan üretiyor** (artımlı değil) → tek bir `WHERE`
koşulu eklemek temiz bir değişiklik, geçmiş veriyi bozmaz.

---

## 5. Adalet — kanıtlanabilir çekiliş

`ORDER BY random()` adil **olabilir** ama kanıtlanabilir değildir. İşletmenin düzenlediği
bir çekilişte kullanıcı haklı olarak sorar: *"işletmenin tanıdığı mı kazandı?"*

### 5.1 Commit-reveal

```
Katılım AÇILMADAN ÖNCE
    seed    = secrets.token_bytes(32)                  → cekilis_gizli.seed  (gizli)
    taahhut = sha256(seed).hexdigest()                 → cekilisler.taahhut  (HERKESE açık)

Katılım penceresi kapandığında
    skor(u) = HMAC-SHA256(key=seed, msg=f"{cekilis_id}:{u}")    her katılımcı u için
    kazananlar = skora göre artan sırala, ilk `odul_adet`
    seed AÇIKLANIR                                     → cekilisler.seed_aciklandi

Doğrulama — herkes yapabilir
    1) sha256(seed_aciklandi) == taahhut               ✓ tohum sonradan değiştirilmemiş
    2) skorları yeniden hesapla, sırala                ✓ kazananlar gerçekten bunlar
```

**Neden `user_id`, `katilim_id` değil:** `katilim_id`'yi platform üretir; `user_id` zaten var
olan ve platformun çekiliş anında seçemediği bir değer.

**Neden `cekilis_id` mesaja giriyor:** aynı kullanıcının skoru her çekilişte farklı olsun;
çekilişler arasında korelasyon kurulamasın.

**Primitif zaten depoda:** `shared/qr_sign.py` HMAC-SHA256 + `hmac.compare_digest` kullanıyor.
Yeni bağımlılık yok.

### 5.2 İşletmeye karşı tam koruma

**Tohum platformda, çekilişten çıkarı olan taraf işletme.** İşletme:
- tohumu göremez → skorları hesaplayamaz
- katılımcı listesini değiştiremez
- çekiliş sonucunu etkileyemez

Bu, kriptografinin **gerçekten** bir şey kanıtladığı temiz bir senaryo. Askıda versiyonunda
bu netlik yoktu (tohumu tutan ile çekilişi yapan aynı taraftı).

### 5.3 Dürüstlük notu — kalan boşluk

> Bu şema, **yayınlanan katılımcı listesi verildiğinde**, seçim fonksiyonunun katılımları
> gördükten sonra eğilmediğini kanıtlar.
>
> Şunu **kanıtlamaz:** *platformun kendisi* tohumu baştan bildiği için, katılımlar geldikçe
> skorları hesaplayıp kendi hesabını **öğüterek** (offline `user_id` denemesi) ilk N'e sokabilir.

Bu, projenin başka yerlerindeki dürüstlük notlarıyla aynı ruhta (*"konum taklit edilebilir;
bu rozetler KANIT değil İŞARETTİR"*).

**Kapatan opsiyonel katman:** taahhüt anında **henüz var olmayan** bir kamusal rastgelelik
karıştırılır — `final = HMAC(seed, drand_round_degeri)`. `drand` (League of Entropy)
ücretsiz, imzalı, doğrulanabilir; HTTP API'si ~10 satır. Erişilemezse tohum-tek moduna
düşülür ve **bu kayda geçer**, sessizce gizlenmez. Bkz. §9 Dilim C.

---

## 6. Coğrafya, zaman, zamanlayıcı

### 6.1 İki farklı yarıçap

| Aşama | Yarıçap | Neden |
|---|---|---|
| **Katılım** | `CEKILIS_KATILIM_RADIUS_M` ≈ 10 km | Bölgedesin — evinden, işinden katılabilmelisin |
| **Kupon kullanımı** | `CHECKIN_RADIUS_M` = 150 m (mevcut) | Dükkândasın |

Mesafeyi **sunucu ölçer** (`ST_Distance`, `businesses_repo.measure_distance` deseninin
aynısı). İstemcinin "yakınım" iddiasına güvenilmez. `is_mock` ve `accuracy_m` frenleri de
check-in'deki gibi aynen uygulanır.

**Neden coğrafi kısıt zorunlu:** İstanbul'daki çekilişi Kars'tan kazanan kişi kuponu
kullanamaz → ödül boşa gider → hem kazanan hem işletme kaybeder, çekilişin anlamı kalmaz.

**Düzeltme (2026-08-24):** `cekilis_repo.get_coupon()` yalnızca `cekilis_kuponlar`
tablosunu okuyordu, `cekilisler`/`businesses` JOIN'i yoktu (`my_coupons()`'ta vardı, burada
unutulmuştu). Sonuç: `/kupon/kullan` başarılı yanıtındaki `odul_adi`/`business_name` hep
`null` dönüyordu — mobil (`KuponlarimScreen.kt`) bu alanları zaten `"{odulAdi ?: "Ödülün"}
teslim alındı. Afiyet olsun!"` şeklinde null-fallback'li okuyordu, yani özellik ekranda
**vardı** ama ürün adı hiç görünmüyordu. `get_coupon()`'a `my_coupons()`'taki JOIN deseni
taşındı; `tests/test_cekilis_dogrulama.py::test_kupon_iki_kez_kullanilmaz` artık bu iki
alanı da doğruluyor.

**Oluşturma ekranı — serbest giriş kararı (2026-08-24):** `CekilisOlusturScreen.kt`'de
`odul_adet`, `katilim_saat`, `kupon_gecerlilik_gun`, `katilim_yaricap_m` başta 3'lü sabit
segmentli seçimle (örn. 3/5/10 kişi) sınırlıydı — backend zaten Pydantic `Field(ge=.., le=..)`
ile bu dört alanda serbest tam sayı kabul ediyordu, kısıtlı olan yalnızca UI'ydı. İşletme
sahibi her tam sayıyı kendisi girebilsin istendiği için 3 Figma alternatifi üretildi (aynı
dosya, node `117:2`/`117:49`/`117:116`): A-sade TextField, B-stepper (−/+ ile artır-azalt +
sayıya dokunup yazma), C-slider. **B seçildi.** Kırpma (`coerceIn`) hem ekranda (erken görsel
geri bildirim) hem `CekilisOlusturViewModel`'de (tek doğruluk kaynağı, sunucudaki aralıklarla
birebir) uygulanıyor — yalnızca View'da bırakılsaydı ileride başka bir View'dan gelecek
doğrudan çağrı kırpmayı atlardı. `katilim_yaricap_m` ekranda km gösterilir (backend metre
tutar); dönüşüm ekranda yapılır, ViewModel hâlâ metre cinsinden `[100, 100_000]` sınırlar.

### 6.2 İki ayrı sayaç

| Pencere | Tipik | Bitmezse |
|---|---|---|
| **Katılım penceresi** | 48 saat | Çekiliş hiç çekilmez |
| **Kullanım penceresi** | 7 gün | Kupon sonsuza kadar açık kalır, işletme belirsizlikte |

Emsal: kampanyalarda (#35) `expires_at` **zorunlu** —
*"süresiz kampanya, unutulmuş kampanyadır."*

### 6.3 Zamanlayıcı ve `rule.md` KURAL 4 ile görünürdeki çelişki

Çekiliş **zamana bağlı** bir olay, ama Redis Streams'te gecikmeli teslim yok. Çözüm:

```
ZADD cekilis:zamanlayici {katilim_bitis_epoch} {cekilis_id}     ← çekiliş açılırken
ZRANGEBYSCORE cekilis:zamanlayici 0 {now}                       ← worker döngüsünde
   → POST /business-api/internal/cekilisler/{id}/cek → ZREM
```

**KURAL 4 "cronjob yok" diyor. Bu ihlal mi?** Hayır — gerekçesi yazılmalı: kuralın hedefi,
v1'deki hatayı tekrarlamamaktı (*iş mantığını 5 dakikada bir tüm tabloyu tarayarak yeniden
hesaplamak*). Burada **tetikleyen olay zamanın kendisi** ve başka hiçbir sinyal yok — kullanıcı
bir şey yapmıyor ki event çıksın. Ayrıca `shared/consumer.py`'nin `XAUTOCLAIM` idle kontrolü
de zaten zaman temelli bir yoklama; desen projeye yabancı değil.

**Reddedilen alternatifler:**
- *Tembel çekiliş* (biri okuduğunda çek): kazananın bildirim alması gerekiyor; kimse
  okumazsa kimse haber almaz.
- *İşletme elle çeksin*: oyalayabilir; ayrıca otomatik çekiliş, güven açısından daha güçlü.

Worker **DB'ye dokunmaz**, iç uca POST atar — `rating_worker` deseninin aynısı.

---

## 7. Kupon kullanımı — mevcut QR altyapısını aynen kullan

Kazanan, işletmenin **masadaki mevcut QR'ını** (#47) okutarak kuponu kullanır. Sunucu
sırayla doğrular:

1. `qr_sign.parse_payload` + `verify` → QR gerçekten **bu işletmenin** mi (HMAC, `compare_digest`)
2. `ST_Distance` → kullanıcı gerçekten **orada** mı
3. Kupon geçerli mi · süresi dolmamış mı · **daha önce kullanılmamış** mı
4. Kupon kullanılır + `promosyon = true` check-in açılır (§4)

**Kazanç:** işletme tarafına yeni tarayıcı arayüzü **gerekmez**. Mobilde `rememberQrOkuyucu`
zaten var, akış check-in ile birebir aynı.

**Sıra kritik — bu turda öğrenilen dersin uygulanması:** 2026-08-22'de canlıda yakalanan hata,
QR doğrulamasının "zaten aktif ziyaret var" kısayolundan **sonra** çalışmasıydı; geçersiz QR
sessizce kabul edilmiş görünüyordu. Burada da **doğrulama önce, kısayol sonra**.

---

## 8. Sybil gerçeği

`services/auth/routers/auth.py` yalnızca e-posta tekilliğini kontrol ediyor; **telefon
doğrulaması yok** → bir kişi sınırsız hesap açabilir. Kriptografi bunu çözmez; §5'teki
commit-reveal sahte katılımcıya karşı **tamamen etkisizdir**.

| Fren | Ne yapar | Maliyeti |
|---|---|---|
| **Hesap yaşı ≥ N gün** | saldırıyı önceden planlamayı zorunlu kılar | sıfır |
| **Çekiliş başına tek katılım** | `PRIMARY KEY (cekilis_id, user_id)` | sıfır |
| **Kazanma soğuması** | son 30 gün içinde kazanan elenir → hasar sınırlı | bir sorgu |
| **Cihaz sinyali** | `auth_db.device_tokens` zaten var; aynı FCM token'ının birden çok hesapta görünmesi bedava sinyal | bir iç uç |

**En güçlü fren mimaride değil fizikte:** ödülü almak için **dükkâna gitmek** şart.
10 hesapla kazanan biri aynı dükkâna 10 kez gidip 10 kek almak zorunda — ve her seferinde
aynı yüzle. Getiri kendini sınırlıyor.

`TRUST_MIN_VERIFIED` eşiğinin gerekçesiyle aynı felsefe:
**sahteciliği imkânsız kılmıyoruz, maliyetini artırıyoruz.**

---

## 9. Uygulama sırası

| Dilim | İçerik | Neden bu sıra |
|---|---|---|
| **A — ✅ TAMAMLANDI (2026-08-23)** | Migration (4 tablo + 3 ALTER) · `cekilis_repo.py` · `cekilis.py` router (9 uç) · commit-reveal çekilişi · QR ile kupon kullanımı · **promosyon bayrağı + `recompute_stats` dışlaması** (plandan öne çekildi — bkz. not) · `scripts/cekilis_dogrula.py` · 15 test (261/261 suite yeşil) | Özelliğin kalbi ve tüm adalet iddiası burada. Manipülasyon koruması (§4) plana göre B'de kalsaydı, A tek başına test edilince korumasız promosyon ziyaretleri puan ortalamasını kirletirdi — gerçek bir hata olurdu, o yüzden A'ya alındı |
| **B — ✅ TAMAMLANDI (2026-08-23)** | `workers/cekilis_worker/` (zamanlayıcı — `cekilis:zamanlayici` ZSET'ini periyodik yoklar, süresi geçmiş çekilişler için `internal/cek` ucunu POST eder, sonra ZREM eder) · "yeni çekiliş" ve "kazandın" bildirimleri (`EVENT_PUSH_CEKILIS_YENI`/`_KAZANDIN`, **`STREAM_PUSH` üzerinden** — bkz. not) · 7 test (`test_cekilis_zamanlayici.py`, tam suite 272/272 yeşil — drand katmanı [§5.3] bu turda paralel ilerledi, sayı onu da içeriyor) | Otomasyon; A'da çekiliş elle/`internal` uçla tetikleniyordu |
| **C — ✅ TAMAMLANDI (2026-08-23)** | **Mobil** (ayrı depo, Figma "B — Bilgi yoğun" seçildi): 6 ekran (akış, detay+katılım, doğrulama, kuponlarım, işletme oluşturma, işletmelerim) + 6 ViewModel + network katmanı + nav girişleri, `assembleDebug` BUILD SUCCESSFUL. **`drand` katmanı** (`shared/drand.py`, `20260823100000_cekilis_drand.sql`): öğütme saldırısı kapatıldı — bkz. §5.3, 4 test (`test_cekilis_drand.py`). **Ek:** mobil için gereken iki uç sonradan eklendi — `GET /cekilisler/{id}` (işletme JOIN'i eksikti, düzeltildi) ve `GET /cekilisler/kuponlarim`, 3 test | Vitrin katmanı ve platformun kendi öğütme saldırısına karşı kapanan boşluk |

| **D — ✅ TAMAMLANDI (2026-08-23)** | **İptal + erken çekiliş.** Migration `20260823180000_cekilis_iptal.sql` (`iptal_sebebi`, `iptal_edildi_at`, `erken_cekildi`) · `cancel_by_owner` / `schedule_early` / `restore_schedule` · iki uç (`POST /cekilisler/{id}/iptal`, `POST /cekilisler/{id}/simdi-cek`) · `EVENT_PUSH_CEKILIS_IPTAL` · KVKK boşluğu kapatıldı · 15 test (`test_cekilis_iptal.py`, tam suite **293/293** yeşil) | İşletmenin çekilişi geri alması ya da öne çekmesi için hiçbir yol yoktu; ikisi de gerçek ihtiyaç. Zor kısım kod değil, **kanıtın korunması** — bkz. aşağıdaki not |

### Dilim D — mobil (2026-08-23)

Figma'da üç gerçek alternatif üretildi (`rule.md` KURAL 1) ve kullanıcı **B — Bilgi yoğun**'u
seçti (node `100:2`, dosya `4Xgb6kXcquwIrhgyHZtjUB`, işletme satırı).

**Neden B kazandı:** bu iki eylem de **geri alınamaz** — iptal katılana bildirim gönderir,
erken çekiliş kazananı belirler. A (kartta satır içi bağlantılar) ve C (alt sayfa) kararın
dayandığı veriyi taşıyacak yere sahip değildi. B, eylemleri çıplak düğme olarak değil
**3'lü sayaç şeridi (katılımcı / ödül / kalan süre) + adalet kanıtı kartı (taahhüt +
rezerve edilen drand round'u) + açıklamalı eylem kartları** olarak sunuyor.

**Yeni ekran ayrı tutuldu:** `CEKILIS_YONETIM` ≠ `CEKILIS_ISLETME_DETAY`. İkincisi çekiliş
BİTTİKTEN sonra kazananları gösteriyor, birincisi çekiliş HÂLÂ AÇIKKEN müdahale ediyor —
çekilişin iki farklı evresi tek yüzeyde çakıştırılmadı. `Çekilişlerim` listesinde kart
tıklaması `durum`a göre dallanıyor.

Ekran iki uçtan besleniyor: `GET /cekilisler/{id}` (ödül, durum, taahhüt, drand round) ve
`GET /cekilisler/{id}/dogrula` (katılımcı **sayısı** — detay ucu bunu döndürmüyor). İkinci
çağrı başarısız olursa ekran yine açılır, yalnızca sayaç 0 görünür.

Eylem kartları `durum != 'katilima_acik'` ya da pencere kapalıysa **hiç çizilmez** —
backend zaten 409 döndürüyor, ekran kullanıcıyı boşuna hataya göndermiyor.
`assembleDebug`: 0 hata + BUILD SUCCESSFUL.

### Dilim E — kaybeden kullanıcının sonucu ve kanıtı (2026-08-23)

**Bulunan boşluk (kullanıcı sordu):** çekilen çekiliş `feed`ten düşüyordu
(`durum='katilima_acik'` filtresi) ve `cekilis_katilimlar` tablosunu okuyan **hiçbir
dışa açık uç yoktu**. Kazanan kuponunu "Kuponlarım"da görüyordu; **kaybeden hiçbir şey
göremiyordu** — ne sonucu, ne de doğrulama ekranını.

Bu yalnızca bir eksik ekran değildi: bu projenin farklılaştığı iddia **kanıtlanabilir
adalet**. Commit-reveal, drand, bağımsız doğrulayıcı script — hepsi vardı ama **kanıtı
görmesi gereken kişi (kaybeden) ona ulaşamıyordu**. Kazananın kanıta ihtiyacı yok,
zaten kazandı.

**Yapılanlar:**
- Yeni uç `GET /cekilisler/katildiklarim` — katılım geçmişi + `taahhut`/`seed_aciklandi`
  (kanıta giden yol) + `katilimci_sayisi` ("kaç kişiyle yarıştım"). `kazandi` ayrı bayrak
  değil, **kupon satırının varlığından** türetiliyor: kupon zaten yalnızca kazananlara
  açılıyor, tek doğruluk kaynağı o. Rota `/{cekilis_id}`ten ÖNCE tanımlı (regresyon
  testi var).
- Yeni olay `EVENT_PUSH_CEKILIS_SONUC` — çekiliş anında **katılan herkese** bildirim.
  Kazanana `_KAZANDIN`, kazanamayana `_SONUC`. İkisi ayrı tür: kaybedene "Kazandın!"
  göndermek yanlış, hiç göndermemek ise onu sonuçtan habersiz bırakıyordu. Metin
  bilerek "kaybettin" demiyor — bildirim kanıta giden kapı, kötü haberin kendisi değil.
- Mobil: `Kuponlarım` ekranı **iki üst sekme** kazandı (Figma **B — Bilgi yoğun**,
  kullanıcı seçti). Katıldıklarım sekmesinde özet şeridi (katıldım/kazandım/bekliyor)
  ve her kartta **kanıt satırı** — taahhüt, drand round'u, katılımcı sayısı — artı
  "Adalet kanıtını doğrula" bağlantısı.

**Neden ayrı VM açılmadı:** iki sekme tek ekranın parçası ve durumları birbirine bağlı
(kupon kullanılınca katılım kaydının kupon durumu da değişir). İki VM, tek ekranda iki
ayrı yaşam döngüsü demekti.

8 yeni test, **301 test yeşil**. `assembleDebug` 0 hata + BUILD SUCCESSFUL.

### Dilim F — ödül görseli + kazananın görünür kimliği (2026-08-23)

İki ayrı boşluk, **ortak sebep**: veri başka veritabanındaydı ve kimse taşımıyordu.

**1) Ödül fotoğrafı.** Kart "5 × Erdo Bulgur" yazıp görsel göstermiyordu. Fotoğraf
`menu_items.food_photo_url`'de (menu_db); `internal/menu/{id}/ozet` ucu yalnızca
`business_id`/`food_name`/`active` döndürüyordu — o uç "sahiplik + aktiflik doğrula"
için yazılmıştı, kart çizmek için değil. Uca `food_photo_url` eklendi ve çekiliş
açılırken `odul_foto` olarak **snapshot**'landı.

**Neden snapshot, JOIN değil:** `odul_adi` de aynı sebeple kopyalanıyordu. İşletme
ürünü değiştirebilir, fotoğrafını güncelleyebilir ya da silebilir; geçmiş bir çekilişin
ödülü **açıldığı andaki** hâliyle kalmalı — aksi hâlde kullanıcı "ben buna
katılmamıştım" der ve haklı olur.

**2) Kazananın kimliği.** Doğrulama ekranı kazananları 64 karakterlik UUID olarak
listeliyordu; işletme sahibi kimin kazandığını anlayamıyordu. `kazanan_profilleri`
alanı eklendi (username + foto), User servisinin yeni `internal/users/batch` ucundan
çözülüyor.

> ⚠️ **`kazananlar` alanı DEĞİŞMEDİ, yanına eklendi.** Bağımsız doğrulayıcı
> (`scripts/cekilis_dogrula.py`) skoru `HMAC(seed, "cekilis_id:user_id")` ile
> hesaplıyor — matematik UUID'siz çalışmaz. İsimler insan için, kimlikler kanıt için;
> ikisi yan yana durur. Ekranda da öyle: isim büyük puntoda, kısaltılmış kimlik altında.
>
> Profil çözümü **best-effort**: User servisi erişilemezse ekran ham UUID'ye düşer ve
> **doğrulanabilirlik bundan etkilenmez** — regresyon testi bunu sınıyor.

**Gizlilik kararı:** yalnız KAZANANLARIN adı çözülür, katılımcı listesinin değil.
Katılımcıları isimle yayınlamak "şu kullanıcı şu işletmenin yakınındaydı" bilgisini
herkese açardı — bir konum sinyali. Proje aynı gerekçeyle `business_view_stats`'te
kimin baktığını hiç kaydetmiyor. Kazananlar ise çekilişin **ilan edilen** sonucudur.

7 yeni test, **308 test yeşil**. `assembleDebug` 0 hata + BUILD SUCCESSFUL.

### Dilim G — katılımcı sayısı akışta (2026-10-02)

Mobil Keşfet'in "Fırsatlar" bölümü (hikâye halkaları + canlı geri sayım kartı) "48 kişi
katıldı" gösteriyor. Sayı yalnız `katildiklarim`/sonuç yanıtlarında vardı; açık çekilişleri
listeleyen uçlarda yoktu. `CekilisOut`'a `katilimci_sayisi` eklendi; `feed`, `nearby`,
`active_for_business`, `list_own` ve `get` aynı alt sorguyu (`_KATILIMCI`) taşıyor.

- **Maliyet:** `cekilis_katilimlar` PK'sı `(cekilis_id, user_id)` → sayım yalnız index
  taraması, migration gerekmedi.
- **Gizlilik:** yalnız SAYI döner; katılanların kimliği bu uçlarda yok (mobil avatar çizmez).
- **Oluşturma yanıtı** `RETURNING _COLS` olduğu için 0 döner (alan varsayılanı).

3 yeni test (`test_cekilis_katilimci_sayisi.py`): yeni çekilişte 0; iki katılımda dört uç da 2
(tekrar katılım sayıyı artırmaz); işletmenin kendi listesinde de görünür. Çekiliş test
dosyalarının tamamı yeşil (61).

### Dilim D notu — erken çekiliş kanıtı nasıl korundu

Naif çözüm ("`/cek` ucunu hemen çağır") **kanıt katmanını sessizce düşürürdü.**
`drand_round` açılışta `katilim_bitis`e göre taahhüt edilmişti; erken çekilirse o round
**henüz üretilmemiş** olur, `fetch_randomness` None döner ve sistem tohum-tek moduna
düşer. Daha kötüsü: round'u "şimdi"ye göre yeniden hesaplamak, değeri **zaten bilinebilir**
bir round'a taahhüt etmek demektir — kriptografik olarak sahte bir güvence.

**Seçilen çözüm:** çekiliş tuşa basılınca değil **~90 sn sonra** yapılır. Round,
gelecekteki o ana göre yeniden taahhüt edilir (içeriği hâlâ kimsenin bilemeyeceği bir
değer), ZSET skoru öne çekilir ve çekilişi **mevcut `cekilis-worker`** yapar. Yeni bir
mekanizma yok; erken çekiliş toplam ~30 satır. 90 sn'nin kaynağı: drand periyodu ~30 sn +
worker yoklama aralığı 30 sn, iki tarafa da bir periyot pay.

`taahhut` (= `sha256(seed)`) katmanına **hiç dokunulmaz** — açılışta yayınlandı, erken
çekilişten etkilenmez. `erken_cekildi` ayrı bir sütun: `drand_kullanildi=false` bugüne
kadar hem "drand erişilemedi" hem "round üretilmemişti" demekti, ikisini tek bayrakta
ezmemek için.

**İptalin sınırı:** yalnızca katılım penceresi **açıkken**. Pencere kapandıktan sonra
iptal bilerek yasak — katılımcı listesi kesinleştikten sonra iptal edebilmek,
"istemediğim kişiler var" diye çekilişten kaçmayı mümkün kılar ve §5.1'in adalet
iddiasını zedelerdi. İptalde tohum **açıklanmaz** (katılımcısız iptalle aynı gerekçe).

### Dilim B notu — iki mimari karar

**`STREAM_CEKILIS` açılmadı, `STREAM_PUSH` kullanıldı.** §2.3'ün gerekçesi
(Kafka/Istio/Notification Service "gereksiz" — `RAKIP_ANALIZI.md` §5) burada tekrar
işledi: kampanya (#35) bildirimlerinin kanıtladığı gibi teslimat zaten özellikten
bağımsız, hep `STREAM_PUSH` + push-worker'dan geçiyor. Çekiliş için ayrı bir stream +
ayrı bir bildirim-worker'ı açmak, projenin kendi emsaliyle çelişen bir over-engineering
olurdu. `shared/event_bus.py`'deki `STREAM_CEKILIS` sabiti SİLİNDİ; yerine
`EVENT_PUSH_CEKILIS_YENI`/`EVENT_PUSH_CEKILIS_KAZANDIN` (STREAM_PUSH'a event türü
olarak akan) ve `CEKILIS_ZAMANLAYICI_KEY` (ZSET anahtarı, yazan/okuyan iki tarafın
ortak sabiti) eklendi.

**Zamanlayıcı ZADD'i KRİTİK, best-effort DEĞİL.** `create_cekilis`'te iki farklı
yayın var ve ikisi AYNI kategoride değil:

| Yayın | Kategori | Başarısız olursa |
|---|---|---|
| `cekilis:zamanlayici` ZADD | **fonksiyonel zorunluluk** (#21 e-posta kodu, KVKK silme ile aynı) | Çekiliş `mark_cancelled` ile İPTAL edilir, kullanıcıya 503 döner — DB'de "katilima_acik ama hiç çekilmeyecek" sahipsiz bir satır KALMAZ |
| "Yeni çekiliş" push bildirimi | best-effort (`create_campaign` deseninin aynısı) | Loglanır, çekiliş yine de açık kalır (201) |

Gerekçe: ZADD olmadan çekiliş asla otomatik çekilmez — worker onu hiç göremez.
Bildirim ise yalnızca "haberin olsun" niteliğinde; gitmese de çekiliş fonksiyonel
kalır. `tests/test_cekilis_zamanlayici.py` her iki dalı da ayrı ayrı sınar
(`test_zamanlayiciya_yazilamazsa_503_ve_cekilis_iptal_edilir` vs.
`test_bildirim_yayinlanamasa_da_cekilis_acik_kalir`).

**Test altyapısı notu:** `httpx.ASGITransport` FastAPI `lifespan`'i (dolayısıyla
`event_bus.init_queue`) ÇALIŞTIRMAZ — `tests/conftest.py`'deki `business_client`
fixture'ı bu yüzden `db.init_pool()` ile AYNI nedenle kuyruk istemcisini de elle
açıp kapatacak şekilde genişletildi (ZADD `get_queue()`'yu doğrudan çağırıyor,
`sent_mails` yamasının kapsamı dışında — bkz. §6.3).

### Dokunulacak dosyalar

**Yeni:** `services/business/repository/cekilis_repo.py` ·
`services/business/routers/cekilis.py` · `services/business/migrations/<ts>_cekilis.sql` ·
`workers/cekilis_worker/` · **`scripts/cekilis_dogrula.py`** (bağımsız doğrulayıcı —
servisten hiçbir şey import etmez) · `tests/test_cekilis_*.py`

**Değişti (A):** `services/business/main.py` (router include) ·
`services/business/repository/businesses_repo.py` (`recompute_stats` promosyon dışlaması +
check-in/star/comment bayrağı) · `tests/conftest.py` (TRUNCATE listesi).
Not: `katilim_yaricap_m` ENV DEĞİL, `CekilisCreate` gövdesinde çekiliş başına donmuş bir
alan (§3) — planlanan `CEKILIS_KATILIM_RADIUS_M` env'i bu yüzden hiç eklenmedi.

**Değişti (B):** `shared/event_bus.py` (`STREAM_CEKILIS` SİLİNDİ — bkz. yukarıdaki not;
`EVENT_PUSH_CEKILIS_YENI` · `EVENT_PUSH_CEKILIS_KAZANDIN` · `CEKILIS_ZAMANLAYICI_KEY`
eklendi) · `services/business/routers/cekilis.py` (`create_cekilis` ZADD + bildirim,
`cek_cekilis` kazanma bildirimi) · `workers/push_worker/worker.py` (iki yeni şablon) ·
`docker-compose.yaml` (`cekilis-worker` bloğu) · `.env` **ve** `.env.example`
(`CEKILIS_POLL_INTERVAL_S`) · `services/business/requirements.txt` (`httpx` eksikti,
Dilim A'dan kalan bir boşluktu — eklendi) · `tests/conftest.py` (`business_client`
fixture'ı `event_bus.init_queue`/`close_queue`'yu elle çağırır oldu — bkz. yukarıdaki
test altyapısı notu)

**Entegrasyon:** akış uçları `campaigns/feed` deseninin kardeşi olur
(`GET /business-api/cekilisler/feed`, `.../yakinimdaki`); bildirimde
`campaigns_repo.followers_nearby` mantığı kullanılır (daha önce bu işletmeye oy/yorum vermiş
kullanıcılar — coğrafi değil **ilgisel** yakınlık, gizlilik gereği). Mobilde bu turda yazılan
`CampaignFeedScreen` genişletilir.

**KVKK:** çekiliş verisi promosyon verisidir; işletme silinince CASCADE ile gider. Kullanıcı
silinince `cekilis_katilimlar` **ve** `cekilis_kuponlar` satırları **silinir**
(`businesses_repo.delete_business_data`).

> ⚠️ **Bu satır 2026-08-23'te düzeltildi.** Doküman önce "kullanılmış kupon kaydı
> `ANONIM_KULLANICI`ya devredilir" diyordu (yorumlardaki anonimleştirme deseninden
> genellenerek). **Uygulanamaz:** `cekilis_kuponlar`'da `UNIQUE (cekilis_id, user_id)`
> var — aynı çekilişte kazanmış iki kullanıcı hesabını silerse ikisi de aynı anonim
> kimliğe düşer ve ikinci UPDATE kısıtı ihlal eder. Yorumda bu sorun yok, çünkü
> `business_comments.sender_id` üzerinde tekillik kısıtı yok.
>
> Silmek ayrıca `check_ins` davranışıyla **tutarlı**: kuponun açtığı check-in zaten
> siliniyordu, kuponu tek başına tutmanın anlamı kalmıyor. Promosyon puanının
> ortalamadan dışlanması bundan **etkilenmez** — o, anonimleştirilen yorumun üstündeki
> `promosyon_ziyareti` bayrağına bakar, kupona değil.

---

## 10. Doğrulama ve jüri demosu

### `pytest` ile kanıtlanacak davranışlar

- **Çekiliş determinizmi:** aynı tohum + aynı katılımcı listesi → aynı kazananlar
- **Taahhüt doğrulaması:** `sha256(açıklanan_tohum) == taahhut`
- **Bağımsız doğrulanabilirlik:** test, servisin çekiliş kodunu **çağırmadan** kazananları
  sıfırdan hesaplayıp eşleştirir — *asıl kanıt bu*
- **Manipülasyon koruması:** promosyon ziyaretinde verilen 5 yıldız → `average_star` **ve**
  `average_star_verified` **değişmez**; aynı kullanıcının 3 hafta sonraki normal ziyareti **sayılır**
- Yarıçap dışından katılım → 409 · `is_mock` → 409 · ikinci katılım → 409
- Süresi dolmuş kupon → 410 · başka işletmenin QR'ı → 403 · iki kez kullanım → 409
- KVKK: kullanıcı silinince katılım gider, kullanılmış kupon anonimleşir

### Jüri demosu (~4 dakika)

| # | Adım | Ne kanıtlar |
|---|---|---|
| 1 | İşletme hesabıyla "5 kişiye kek" çekilişi aç → **taahhüt ekranda görünür** | Tohum katılımdan önce bağlandı |
| 2 | 3 hesapla katıl (biri yarıçap dışından → **409**) | Coğrafi adalet, sunucu taraflı ölçüm |
| 3 | Katılım penceresini kapat → worker çekilişi çeker → tohum açıklanır | Zamanlayıcı + dağıtık bileşen |
| 4 | **`python -m scripts.cekilis_dogrula --cekilis-id <id>`** — jüri gözü önünde bağımsız doğrulama | **Kanıtlanabilir adalet** ⭐ |
| 5 | Kuponu masadaki QR ile kullan | Fiziksel varlık doğrulaması |
| 6 | Kazanan 5 yıldız versin → **ortalamanın değişmediğini göster** | **Platform bütünlüğü koruması** ⭐ |

Adım 4 ve 6 yıldız. Beklenen çıktı (adım 4):

```
taahhüt doğrulandı :  sha256(tohum) == 9f3c...            ✓
katılımcı sayısı   :  3
bağımsız hesaplanan kazanan(lar) :  a41f...
sunucunun bildirdiği kazanan(lar):  a41f...
SONUÇ: EŞLEŞTİ — çekiliş doğrulanabilir.
```

**Neden ayrı script:** aynı kodu çağırıp "kendi kendini doğruladı" demek hiçbir şey
kanıtlamaz. Doğrulayıcı `scripts/` altında, servisten hiçbir şey import etmeden, yalnız
`hashlib` + `hmac` ile yazılır.

**Demonun sınırı (jüri sorarsa hazır cevap):** §5.3'te yazıldığı gibi commit-reveal,
*platformun kendi* öğütme saldırısına kapalı değil; onu kapatan drand katmanı **Dilim C**'de.
Savunma değil, sınırın kabulü.

---

## 11. Ek: üç kapıdan geçen diğer fikirler

`RAKIP_ANALIZI.md` §1'deki üç kapıdan (görünürlük · mimariye oturma · kimlik) geçen ve
daha önce reddedilmemiş olanlar:

| Fikir | Ne gerektirir | Neden değerli |
|---|---|---|
| **Alerjen uyarısı** | Kullanıcı alerjisini beyan eder; eşleşen `diet_tags` taşıyan üründe kırmızı uyarı | #11'in üstüne oturur, **yeni altyapı sıfır**, güvenlik değeri gerçek |
| **Erişilebilirlik bilgisi** | `amenities` (#1) alanının genişlemesi | Sıfır altyapı, yüksek sosyal değer |
| **Fiyat alarmı** | Favorilenen ürün zamlanınca push | `price_history` (#24) + favoriler (#5) + push (#13) **zaten var** |
| **İşletme cevap hızı rozeti** | `business_comments.replied_at - created_at` ortalaması | **Türetilir, yeni tablo yok** (`rozetler.py` deseni) |

---

## 12. Terk edilen alternatif: Askıda Yemek (gelecek çalışma)

İlk tasarım, bir **hayırseverin** ödeme yaparak N kişiye yemek ısmarlaması ve platformun %10
komisyon almasıydı. Terk edildi (§0) ama analizi raporda "gelecek çalışma" olarak
anlatılabilir. Kaydedilmeye değer bulgular:

- **Para akışı mimarisi:** bakiye/cüzdan tablosu **asla** tutulmamalı — o tabloyu yazmak
  6493 sayılı Kanun kapsamında lisanssız elektronik para ihracı demektir. Doğrusu: DB
  yalnızca **durum makinesi + PSP işlem referansı** tutar, parayı PSP tutar.
- **Hata senaryoları:** çift çekim → `Idempotency-Key` (#44) · webhook tekrarı →
  `PRIMARY KEY (saglayici, olay_ref)` + ileri-yönlü durum makinesi · webhook hiç gelmezse →
  mutabakat taraması (#42).
- **Yasal sınır:** üçüncü tarafa para dağıtmak TCMB lisansı ya da lisanslı PSP'nin pazaryeri
  ürünü (alt üye işyeri + vergi numarası + KYC) gerektirir.
- **Sandbox gerçeği:** iyzico sandbox ile prod arasındaki fark tek satır (base URL); API
  sözleşmesi, 3DS akışı, webhook'lar ve hata kodları gerçek.

Bu analiz, "neden yapmadınız?" sorusunun cevabı olarak durur — `RAKIP_ANALIZI.md` §5'in
felsefesi: *"'Neden yapmadınız?' sorusunun cevabı olması, yapmış olmaktan çoğu zaman daha iyi
bir mühendislik cevabıdır."*
