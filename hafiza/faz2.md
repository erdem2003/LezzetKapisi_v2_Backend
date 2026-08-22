# Faz 2 — Farklılaşma

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz1.md` · **Sonraki faz:** `faz3.md`
> **Durum ve mimari kararlar:** `DURUM.md`
>
> Bu fazın ortak özelliği: **elde duran parçaların ikisini birleştiriyorlar.** Yeni model, yeni
> servis, yeni kavram gerektirmiyorlar — bu yüzden hem ucuz hem özgünler.
>
> **Ön koşul: Faz 1 bitmiş olmalı.** (#27 ve #28 doğrudan **#12**'nin panelinin içine oturuyor.)
>
> **Devir:** `backend-mikroservis` + `backend-dilim`; yapay zekâ maddeleri (#15 · #17 · #26 · #28)
> `yapay-zeka` + `ai-katmani`; backend+mobil birlikte ise `uctan-uca-ozellik`.
> **Durum:** 7/7 aktif madde ele alındı — hepsi 🔄 (cihaz doğrulaması bekliyor) · (+4 ⏸) · **Son güncelleme:** 2026-08-21


> **Durum işaretleri (2026-08-21 güncellemesi):**
> ✅ bitti ve doğrulandı · 🔄 kod bitti, doğrulama gerçek cihazda/kümede yapılacak · ⬜ başlanmadı · ⏸ ertelendi
>
> 🔄 kullanılan yerlerde eksik olan KOD DEĞİL DOĞRULAMADIR: backend testleri yeşil ve mobil
> derleniyor, ama maddenin "bitti sayılma ölçütü" gerçek telefonda (ya da GKE'de) görülmeyi
> şart koşuyor. O adım kullanıcıda.

---

## Seçim ölçütü — bir madde neden "farklılaşma"?

Faz 1'in üç filtresi (görünürlük · oturma · kimlik) burada yerini tek soruya bırakır:

> **Bu maddeyi rakip yapamıyor mu, yoksa sadece yapmamış mı?**

Bu fazdaki maddelerin çoğunu rakipler **yapamıyor**, çünkü altyapıları yok: etiket sayacı olmayan
bir platform etiket trendi çıkaramaz (#27), fiyat/performans ekseni olmayan bir platform zam
endeksi kuramaz (#24), menü öğesi düzeyinde puanı olmayan bir platform haftalık F/P şampiyonu
seçemez (#32). **Farkımız özellikte değil, veri modelinde.**

İkinci ölçüt: **sıfır yeni bileşen.** Her madde en az iki mevcut parçayı birleştiriyor —
PostGIS + yorum (#23), Whisper + `stream:comment` + BERT (#26), YOLO + `nearby` (#17).

---

## Fazın maddeleri ve sırası

| Sıra | # | Madde | Eski ad | Maliyet | Durum | Rakipte |
|------|---|-------|---------|---------|-------|---------|
| 1 | **#23** | Konumla doğrulanmış yorum | YENİ | 🟡⭐⭐ | 🔄 | **Yok** |
| 2 | **#24** | Zam takibi + bölgesel fiyat endeksi | B9 | 🟡⭐⭐ | 🔄 | **Hiçbirinde yok** |
| 3 | **#32** | Haftalık F/P şampiyonları | YENİ | 🟢⭐ | 🔄 | Var ama **elle** |
| 4 | **#26** | Sesli yorum | YENİ | 🟢⭐ | 🔄 | **Yok** |
| 5 | **#27** | Etiket trendi + erken uyarı | A3 | 🟡⭐ | 🔄 | **Yok** |
| 6 | **#15** | Yorum özeti (LLM) | C1 · G12a | 🟢⭐ | 🔄 | Google · Yelp |
| 7 | **#17** | Fotoğrafla arama (YOLO'yu ürüne bağla) | C2 · G13 | 🟡⭐ | 🔄 | Google Lens kısmen |
| — | **#28** | İşletmeye haftalık aksiyon kartı | YENİ | 🟡⭐ | ⏸ | Veri var, **öneri yok** |
| — | **#31** | Gastro-pasaport / ilçe fethi | YENİ | 🟢 | ⏸ | Kısmen |
| — | **#33** | Bütçe modu ("öğrenci modu") | YENİ | 🟢 | ⏸ | Filtre var, **mod yok** |
| — | **#30** | "Nerede yesek?" grup kararı | YENİ | 🟡 | ⏸ | **Yok** |

```
#23 → #24 → #32 → #26 → #27 → #15 → #17        (aktif zincir)
#12 (Faz 1) ──→ #27 ──→ #28                     (⏸ ön koşulu)
#31 · #33 · #30                                 (⏸ — kritik yolda değil)
```

**Ön koşullar.** #27 ve #28, Faz 1'deki **#12** (işletme paneli) olmadan gösterilecek yer bulamaz.
#32'nin bildirim ayağı **#13**'e (`faz3.md`, push) bağlı — o gelene kadar liste yalnız ekranda
durur. #31 ve #33 tamamı/büyük kısmı mobilde olduğu için **kritik yolu geciktirmez**, boşluk
doğarsa paralel alınabilir.

**Sadece üçü yapılabilecekse:** **#23 → #24 → #17.** Sırasıyla: PostGIS'i güven mekanizmasına
çevirir · Türkiye bağlamındaki karşılığı en yüksek fikri açar · elde duran ama görünmeyen tek
büyük varlığı (YOLO) kullanıcıya taşır.

---

## #23 — Konumla doğrulanmış yorum ("yerinde yazıldı" rozeti) 🟡⭐⭐ ✅

**Rakipte:** ❌ **yok.** Foursquare check-in'e dayanıyor ama **yoruma bağlamıyor**; Yelp ve
Google'da bu biçimde yok. Sahte yorum problemine bu kadar ucuz bir cevap kimsede yok.

**Ne:** Kullanıcı yorum yazarken cihaz konumu işletmenin yakınındaysa, yorum **"yerinde
doğrulanmış"** rozeti alır; listede önce gösterilir, sıralamada ağırlığı yüksek olur.

**Tasarım.** Business Service · `business_db` · **senkron**.
`business_comments.verified_at_location BOOLEAN` + yorum gönderiminde opsiyonel `lat/lng`.
Kontrol tek satır: `ST_DWithin(location, ST_MakePoint($lng,$lat)::geography, 150)` —
`location` kolonu ve GIST indeksi **zaten var**. Yorum listesi `sort=trusted` ile doğrulanmışları
öne alır (whitelist sözlüğüne bir satır).

**Neden bu kadar iyi:** PostGIS'i "harita çizmek" işinden çıkarıp **güven mekanizmasına**
dönüştürüyor. #3 ve #4'ün en görünür, en anlatılabilir parçası.

**Dürüstlük notu:** konum taklit edilebilir; rozet "kanıt" değil **"işaret"** olarak sunulur.
Kullanıcı konum izni vermezse yorum yine yazılır, sadece rozet almaz — **zorunlu değil**.

> **GENİŞLETİLDİ → #46–#50 (2026-08-22).** #23 rozeti getirdi ama **kuralı değil**:
> doğrulanmamış yorum da puanı aynı şekilde etkiliyordu. Üstelik yıldız ortalaması
> `business_comments`'ten değil ayrı `business_stars` tablosundan geldiği için rozet,
> **asıl manipüle edilen şeyi hiç korumuyordu**. Faz 2.5 aynı sütunu ve aynı 150 m
> ölçümünü **koruyarak** üzerine check-in penceresini ve puan kapısını kurar.
> #23'ün dört testi bozulmadan geçer (regresyon kilidi) → #23 ✅ kalır.

**Bitti sayılma ölçütü.** İşletmenin 150 m yakınından yazılan yorum rozetli, uzaktan yazılan
rozetsiz görünüyor; `sort=trusted` doğrulanmışları öne alıyor; konum göndermeyen istemci hata
almadan yorum yazabiliyor (test ile doğrulanmış).

---

## #24 — Zam takibi ve bölgesel fiyat endeksi 🟡⭐⭐ ✅ *(eski B9, genişletilmiş)*

**Rakipte:** ❌ **hiçbirinde yok.** Türkiye bağlamında karşılığı en yüksek fikir.

**Ne:** *"Bu ürün son 3 ayda %62 zamlandı."* · *"Çankaya'da Adana dürüm ortalaması 185 ₺;
bu işletme %14 üstünde."*

**Tasarım.** Menu Service · `menu_db.price_history(menu_id, old_price, new_price, changed_at)` —
`menu_items.food_price` her değiştiğinde satır (uygulama mantığı ya da Postgres trigger).
Bölgesel ortalama `category_ids` + işletmenin ilçesi üzerinden; ⚠️ ilçe `business_db`'de →
**cross-DB join yok**: ya Menu, Business'ın `internal/business-ids` ucunu çağırır (desen mevcut,
`curated`'da yapıldı) ya da mobil birleştirir. Ağır toplulaştırma → `stream:price_index` + worker,
sonucu cache'e yazar.

**Neden özgün:** fiyat/performans ekseni (`RAKIP_ANALIZI.md` §4.1) ile **doğal eş**. "Ucuz mu?"
sorusu tek başına anlamsız; "geçen aya göre ne oldu, mahallenin ortalaması ne?" sorusu anlamlı.

**Bonus:** Bu veri **kamuya açık bir endeks** olarak sunulabilir — projenin bitirme sonrası tek
gerçek "ürün" adayı.

**Bitti sayılma ölçütü.** Bir menü öğesinin fiyatı değiştiğinde `price_history`'ye satır düşüyor;
menü detayında son 3 ayın değişim yüzdesi görünüyor; bölgesel ortalama cross-DB join olmadan
(internal uç ya da mobil birleştirme ile) hesaplanıyor.

---

## #32 — Haftalık fiyat/performans şampiyonları 🟢⭐ ✅

**Rakipte:** editoryal listeler var (Yelp, TripAdvisor) ama **elle** hazırlanıyor; bizimki
tamamen veriden üretilir.

**Ne:** Her hafta otomatik üretilen listeler: *"Bu hafta Ankara'nın en iyi F/P'li 10 yemeği"*,
*"80 ₺ altı en yüksek puanlı öğle yemekleri"*.

**Tasarım.** Menu Service · sorgu zaten var (`curated`, `MIN_RATED` eşiği). Yeni olan: sonucun
**event ile** tazelenmesi ve cache'lenmesi (`leaderboard:fp:{city}:{hafta}`) — **cronjob değil**.
#13 (push, `faz3.md`) ile "bu haftanın listesi çıktı" bildirimi.

**Neden değerli:** F/P eksenimizi **görünür** kılan tek madde. Bugün F/P puanı toplanıyor ama
hiçbir yerde başrol oynamıyor.

**Bitti sayılma ölçütü.** Şehir bazlı haftalık liste cache'ten geliyor, yeni F/P oyu geldiğinde
tazeleniyor; listeyi üreten hiçbir zamanlayıcı (cron) yok.

---

## #26 — Sesli yorum 🟢⭐ ✅

**Rakipte:** ❌ yok.

**Ne:** Kullanıcı yorumu **konuşarak** bırakır; metne dönüşür, BERT etiketler, normal yorum gibi
görünür.

**Tasarım.** **Yeni bileşen sıfır.** `POST /chatbot/transcribe` (Whisper) **zaten var** → dönen
metin normal yorum akışına girer → `stream:comment` → NLP Worker → `labels`. Tek iş: transcribe
ucunu chatbot dışında da kullanılabilir kılmak (ya da Media/NLP tarafına taşımak) ve mobilde ses
kaydı bileşenini yeniden kullanmak — `VoiceRecorder` mobilde **zaten var**.

**Neden değerli:** yorum yazma sürtünmesi içerik üretiminin en büyük engeli. Üç mevcut parçayı
(Whisper + `stream:comment` + BERT) birbirine bağlayan tek madde.

**Not:** Ses dosyası saklanmaz, yalnız metin — hem KVKK hem depolama açısından temiz.
**Devir:** `yapay-zeka` + `ai-katmani`.

**Bitti sayılma ölçütü.** Gerçek cihazda konuşarak bırakılan yorum metne dönüp listede görünüyor
ve NLP Worker tarafından sınıflandırılıyor; ses dosyası hiçbir yerde saklanmıyor.

---

## #27 — Etiket trendi ve erken uyarı 🟡⭐ ✅ *(eski A3)*

**Rakipte:** ❌ yok — etiket sayacı olmadığı için yapamıyorlar.

**Ne:** *"Hijyen şikâyetleriniz son 30 günde %30 arttı."* İşletmeye alarm.

**Tasarım.** Business Service · veri **zaten hazır**: `business_comments.labels` satır bazında,
`created_at` yanında.

```sql
SELECT date_trunc('week', created_at) AS hafta,
       count(*) FILTER (WHERE 0 = ANY(labels)) AS hijyen
FROM business_comments
WHERE business_id = $1 AND classified = true
GROUP BY 1 ORDER BY 1;
```

#12'deki panelin (`faz1.md`) içinde bir kart. Eşik aşılınca #13 (push, `faz3.md`) ile bildirim.

**Neden sunumda güçlü:** istatistik + yapay zekâ + zaman serisi **aynı ekranda birleşiyor**.

**Ön koşul:** #12 (işletme paneli) — kartın duracağı ekran orada açılıyor.

**Bitti sayılma ölçütü.** İşletme panelinde son 8 haftanın etiket eğrisi görünüyor; başka bir
işletmenin verisi istendiğinde 403 dönüyor; `classified=false` yorumlar eğriye katılmıyor.

---

## #15 — Yorum özeti (LLM) 🟢⭐ ✅ *(eski C1 · G12a)*

**Rakipte:** ✅ Google "Know before you go", Yelp Assistant, TripAdvisor. **Bizde yok** —
ama #8 aynı işi *sayısal* olarak yapıyor.

**Ne:** 240 yorumu okumak isteyen yok: *"Kullanıcılar lezzeti ve porsiyonu övüyor; en sık şikâyet
servis hızı ve hijyen. Fiyatlar bölgeye göre ortalamanın biraz üstünde."*

**Tasarım.** Tek OpenAI çağrısı, `summary:business:{id}` cache'i, N yeni yorumda bir tazelenir.
Chatbot servisi zaten OpenAI istemcisi taşıyor. **İstek anında değil, `stream:comment` işlendikten
sonra üret** — kullanıcı beklemez ve mimariyle tutarlı olur.

**İtiraz (kayda değer):** #8 aynı işi **mevcut veriyle ve sayısal olarak** yapıyor; önce o
(Faz 1). Yine de ikisi birlikte güçlü: **sayaç *ne kadar*, özet *ne*.**

**Devir:** `yapay-zeka` + `ai-katmani`.

**Bitti sayılma ölçütü.** İşletme sayfasında özet cache'ten anında geliyor; yeni yorum
sınıflandırıldıktan sonra tazeleniyor; istek yolunda hiçbir LLM çağrısı yok.

---

## #17 — Fotoğrafla arama (YOLO'yu ürüne bağla) 🟡⭐ ✅ *(eski C2 · G13)*

**Rakipte:** Google Lens kısmen yapıyor; **yemek → işletme zinciri kurulmuş hâli yok.**

**Ne:** Kullanıcı bir yemeğin fotoğrafını çeker → YOLO kategoriyi bulur → "yakınındaki en iyi
lahmacuncular" listelenir.

**Tasarım.** **Üç parça da hazır:** `/food-classification/detect_category` var, `nearby` (PostGIS)
var, puanlama var. İş sadece bunları birbirine bağlayan bir ekran + `?category_id=` filtresi.

**Neden değerli:** YOLO şu an kullanıcıya **görünmüyor**; bu madde onu görünür kılan tek şey.
**Devir:** `yapay-zeka` + `ai-katmani`. ⚠️ Ekran tasarımı → önce 3 seçenek (`rule.md`).

**Bitti sayılma ölçütü.** Gerçek cihazda çekilen bir yemek fotoğrafı, o kategoride yakındaki
işletmelerin mesafeye/puana göre sıralı listesine dönüşüyor; YOLO hiçbir sınıf bulamazsa kullanıcı
boş ekran değil anlamlı bir mesaj görüyor.

---

## Sonraya bırakılanlar (⏸)

Aşağıdakiler **yasak değil, öncelik değil.** Faz 2'nin yedi aktif maddesi bitmeden başlanmaz;
#31 ve #33 istisna — tamamı mobilde olduğu için boşlukta paralel alınabilir.

### #28 — İşletmeye haftalık aksiyon kartı 🟡⭐ ⏸

**Rakipte:** Yelp/Google işletmeye **veri** veriyor; **ne yapması gerektiğini** söylemiyor.

**Ne:** *"Bu hafta 3 hijyen, 2 porsiyon şikâyeti geldi. Öncelik: temizlik denetimi. Geçen hafta
cevapsız 4 yorumunuz var."*

**Tasarım.** #27'nin çıktısı + `labels` trendi → **tek LLM çağrısı** → `summary:business:{id}:action`.
**İstek anında değil**, `stream:comment` işlendikten sonra ya da hesaplanmış eşik aşıldığında
bırakılan bir event ile üretilir (cronjob değil).

**Neden değerli:** arz tarafına **fayda** üretir; şu an işletme için ürün yok. Ücretli plan
hikâyesi de buraya oturur. **Ön koşul: #12 + #27.**

### #31 — Gastro-pasaport / ilçe fethi 🟢 ⏸

**Rakipte:** Beli ve Foursquare oyunlaştırıyor ama **coğrafi + kategorik ikisini birden** değil.

**Ne:** Kullanıcının denediği yemek kategorileri ve puan verdiği ilçeler bir harita/ızgara üzerinde
"fethedilmiş" olarak işaretlenir: *"22 kategoriden 14'ü · Ankara'nın 25 ilçesinden 6'sı."*

**Tasarım.** Tamamen **türetilmiş veri** — yeni tablo yok. User Service'te bir uç, `menu_stars` ve
`business_stars` üzerinden `DISTINCT category_id` / `DISTINCT district`. ⚠️ Veri iki DB'de → mobil
iki ucu çağırıp birleştirir. `food_categories` (22 satır) ve `districts` referans tabloları zaten
var.

**Neden ucuz:** profil ekranını dolduruyor, **#10**'la (rozet, `faz3.md`) tek bir şeye dönüşüyor ve
hiçbir yazma yolu eklemiyor. **Kritik yolu geciktirmez** (tamamı mobilde).

### #33 — Bütçe modu ("öğrenci modu") 🟢 ⏸

**Rakipte:** fiyat filtresi hepsinde var; **kalıcı bir mod** olarak yok.

**Ne:** Tek anahtar: üst fiyat sınırı ver, tüm akış ona göre filtrelensin — *"150 ₺ altı, yürüme
mesafesinde, F/P 8+"*.

**Tasarım.** User Service · `users.budget_limit` (tek kolon) → mevcut `search`/`nearby`/`curated`
uçlarına `?max_price=` parametresi (#16'nın altkümesi, `faz3.md`).

**Neden burada:** proje bir üniversite bitirme projesi ve hedef kitlenin bir kısmı öğrenci.
En ucuz "bu uygulama beni anlıyor" hissi. **#24** ile birleşince *"bütçen 150 ₺ ama bu ay ortalama
168 ₺ oldu"* anlatısı çıkar. **Kritik yolu geciktirmez.**

### #30 — "Nerede yesek?" grup kararı 🟡 ⏸

**Rakipte:** ❌ yok. Yemek kararı **her zaman grup kararıdır** ama hiçbir platform bunu modellemiyor.

**Ne:** Bir kişi oturum açar, linki arkadaşlarına atar; herkes filtre/tercih girer (bütçe, mutfak,
mesafe); sistem ortak öneri listesi üretir, grup oylar.

**Tasarım.** Oturum **kısa ömürlü** → yeni tablo bile gerekmez: Cache Redis'te `decision:{session_id}`
(TTL 2 saat), katılımcı tercihleri liste olarak. Öneri üretimi mevcut `nearby` + `curated` + F/P
sorgularının kesişimi. Sonuç ekranı kimliksiz erişilebilir (link ile) → gateway'de ayrı location.

**Neden ilginç:** Redis'i "cache" rolünün dışında **paylaşımlı durum** olarak kullanan ilk özellik;
mimari anlatıya yeni bir başlık ekler. Ayrıca organik yayılma sağlar.
**İtiraz:** gerçek zamanlılık isteniyorsa WebSocket gerekir; ilk sürümde "yenile" yeterli.

---

---

## Bu turda ne yapıldı (2026-08-21)

Yedi aktif maddenin tamamı ele alındı; ⏸ olan dördüne (#28 · #31 · #33 · #30) dokunulmadı.
Backend testle, mobil derlemeyle doğrulandı; gerçek cihaz testi kaldığı için maddeler 🔄.

| Madde | Backend | Mobil |
|---|---|---|
| **#23** | `business_comments.verified_at_location` · yorum ucu opsiyonel `lat/lng` alıyor, rozete **sunucu** karar veriyor (`ST_DWithin(..., 150)`) · `sort=trusted` | Yorum gönderilirken konum istenir (izin yoksa konumsuz gider) · "yerinde yazıldı" rozeti · sıralama çipi |
| **#24** | `menu_db.price_history` (öğe oluşturulurken **başlangıç fiyatı** da yazılır) · `GET /menu-api/menu/{id}/price-history` · `GET /menu-api/price-index` (ilçe için Business'ın internal ucu — **cross-DB join yok**) | Menü detayında zam rozeti + "bölge ortalamasının %X üstünde" satırı |
| **#32** | `GET /menu-api/menu/champions` · cache anahtarı **haftalık** (`leaderboard:fp:{şehir}:{yıl-hafta}`) · yeni F/P oyu işlenince (internal recompute) cache düşürülür → **cronjob yok** | Ana sayfaya "Bu Haftanın Şampiyonları" rafı (boşsa raf hiç çizilmez) |
| **#26** | `/chatbot/transcribe` sohbet dışına da açıldı (hız sınırı eklendi); **ses saklanmıyor** | Menü detayındaki yorum kutusuna "Konuşarak yorum yaz" — mevcut `VoiceRecorder` yeniden kullanıldı, metin kutuya yazılır, kullanıcı düzeltip gönderir |
| **#27** | `label_trend` sorgusu (`count(*) FILTER (WHERE i = ANY(labels))`, haftalık) — panel yanıtının içinde | İşletme panelinde haftalık etiket eğrisi + **erken uyarı** (son iki hafta karşılaştırılır; ≥2 adet ve %30+ artışta uyarı; altı gürültü sayılır) |
| **#15** | `services/chatbot/summary.py` — özet **istek yolunda değil**, NLP Worker yorumu sınıflandırdıktan sonra üretilir ve `summary:business:{id}` cache'ine yazılır; Business servisi yalnız okur. Maliyet frenleri: en az 5 yorum, 5 yeni yorumda bir tazeleme, en fazla 60 yorum | İşletme sayfasında "Kısaca özet" kartı (özet yoksa bölüm hiç çizilmez) |
| **#17** | `GET /menu-api/menu/by-category` (+ konum) · Business'ta `internal/business-ids-nearby` — konum business_db'de, kategori menu_db'de, **id listesi taşınıyor** | **Yeni ekran** `FotoAramaScreen` (+ VM): fotoğraf → YOLO → kategori çipleri → yakındaki en iyiler. Arama ekranından girilir. YOLO bulamazsa **boş ekran değil**, ne yapılacağını söyleyen mesaj |

### Test

`tests/test_faz2_urun.py` — zam yüzdesi, bölgesel endeks, kategoriye göre arama,
şampiyon cache'inin **olayla** tazelenmesi (cron olmadığının kanıtı), favoriler, KVKK silme.

### Not

**#15 ve #17** artık `RAKIP_ANALIZI.md` §4 matrisinde "bizde yok" değil. Matris güncellemesi
faz kapanışında (gerçek cihaz doğrulamasından sonra) yapılmalı.

---

## Bu turda ne yapıldı (2026-08-22) — Faz 2 kapandı

Yedi aktif maddenin tamamı ✅ (⏸ olan #28/#31/#33/#30 kapsam kararı gereği bekliyor).
Kullanıcı gerçek cihazda test etti, çalışıyor.

Yapay zekâ bağımlı üç madde ancak bu turda **canlı** doğrulanabildi, çünkü ilgili
servisler bu tura kadar hiç ayağa kalkmamıştı:

- **#17 (fotoğrafla arama)** — `food-classification` imajı opencv çakışması yüzünden
  çöküyordu; düzeltildi ve servis healthy oldu (ayrıntı: `faz0.md`, 2026-08-22 notu).
- **#8 · #27 (etiketler, etiket trendi)** — `nlp` + `nlp-worker` ayağa kalktı;
  worker `stream:comment`'i `cg-nlp` grubuyla dinliyor.
- **#26 (sesli yorum) · #15 (LLM özeti)** — `chatbot` servisi eksik `redis` paketi
  yüzünden başlamıyordu; eklendi, servis healthy.

⚠️ **Not:** #15'in LLM özeti ve #26'nın Whisper çağrısı gerçek OpenAI anahtarıyla
uçtan uca yalnız kullanıcının cihaz testinde geçti; ayrıca bir yük/maliyet ölçümü
yapılmadı. Ölçüm gerekirse `yuk-testi` skill'i ile ayrıca ele alınır.

---

## Faz bitişi

Yedi aktif madde de ✅ olduğunda `hafiza-senkron` skill'i ile:

1. `RAKIP_ANALIZI.md` §2 panosunda Faz 2 satırları ✅ yapılır.
2. `veri_modeli.md`'ye yeni tablo ve sütunlar işlenir
   (`business_comments.verified_at_location`, `menu_db.price_history`) —
   **hangi DB'de ve neden orada** satırıyla birlikte.
3. `RAKIP_ANALIZI.md` §4 rakip matrisinde **#15** ve **#17** satırları güncellenir
   (artık "bizde yok" değil).
4. **`ozetler/faz2-ozet.html` üretilir** — içerik şartnamesi: `RAKIP_ANALIZI.md` §6.
   Faz 2 için özellikle: `ST_DWithin` doğrulama akışı şeması · fiyat endeksi veri akışı
   (`price_history` → `stream:price_index` → worker → cache) · sesli yorumun üç mevcut parçayı
   birleştiren zinciri (Whisper → `stream:comment` → BERT) · etiket trendi grafiğinin ekran
   görüntüsü · *"rakip yapamıyor, çünkü veri modeli yok"* karşılaştırma tablosu.


---

# Faz 2.5 — Kademeli güven (#46–#50)

> **Sorunun kendisi:** "Bir işletmeye herkes yorum atmasın; gerçekten orada yemek yiyen
> atsın." Sahte yorum bu ürün kategorisinin çekirdek problemi ve bize karşı tamamen açıktı.

## Verilen kararlar ve REDDEDİLEN alternatifler

**Katı kapı REDDEDİLDİ** ("uzaktaysan yazamazsın"). GPS taklidi Android'de geliştirici
seçeneklerinden açılır → kural **kararlı kötü niyetliyi durdurmaz**, ama paket servis
müşterisini, akşam evde yazmak isteyeni ve AVM/bodrumda GPS'i 20–50 m şaşan **gerçek
müşteriyi** engeller. Kolayca aşılan ama dürüstçe kaybedilen kural, iki dünyanın da kötüsü.
→ Yerine **kademeli güven**: herkes yazar, yalnız doğrulanmış olan puana sayılır.

**Dönen/TOTP QR REDDEDİLDİ.** Ekran ya da tablet gerektirir; bir esnaf lokantasının
masasında öyle bir cihaz yok. QR **sabit**: bir kez basılır. "Fotoğrafı sızarsa?" —
zararsız, çünkü check-in ayrıca **konum** da ister. Evdeki kişi metne sahip olsa bile
mesafe testini geçemez. **Sabit sırrı, değişken konum korur.**

**İmzalı check-in bileti REDDEDİLDİ** (HMAC'li kısa ömürlü bilet, menü tarafında sıfır
HTTP). Gerçekten şıktı ama ikinci bir token türü + saklama/yenileme/iptal + istemcinin
taşıma yükü demekti; kota için yine merkezi sayaç gerektiğinden HTTP'yi tam kaldırmıyordu.

**`stream:checkin` ile menu_db'ye kopyalama REDDEDİLDİ.** *Nihai* tutarlı olurdu:
check-in'den 2 sn sonra puan veren **dürüst kullanıcı doğrulanmamış damgası yerdi**.
Bir güven özelliği için mümkün olan en kötü hata türü.

**Mevcut veriye toptan `verified = true` yazmak REDDEDİLDİ.** Veriyi tahrif eder ve geri
alınamaz (hangi satırın gerçekten doğrulandığı bilgisi yok olur). Yerine: **veriye hiç
dokunulmadı**, gösterim kararı router'da bir eşikle veriliyor. Eski ortalamalar
kaybolmuyor, "doğrulanmamış" etiketiyle görünmeye devam ediyor.

## #46 — Konum check-in altyapısı 🟡⭐⭐ ✅

`check_ins` tablosu **business_db**'de: check-in oluşturmak `businesses.location` + GIST
indeksi ister ve işletme yorumu yazılırken doğrulama **aynı sorguda** yapılıyor.
(Favori `user_db`'de çünkü kullanıcıyla okunur; check-in **işletmeyle** okunur.)

**Pencere sütunda (`usable_from` / `expires_at`), sorguda değil.** `now() - interval '24h'`
biçiminde hesaplansaydı, ayar 24 → 6 saate çekildiği an **dün check-in yapmış kullanıcıların
hakkı geriye dönük iptal olurdu**. Sütunda tutulunca her satır, oluşturulduğu andaki
kurala tabi kalır — sözleşme dondurulmuş olur.

**İki ayrı soru, iki ayrı sorgu** (`_ACTIVE_CHECKIN_SQL` / `_OPEN_CHECKIN_SQL`):
"doğrulama şu an geçerli mi" ile "açık kayıt var mı" farklı sorular. Tek sorgu
kullanılınca bekleme süresi dolmadan tekrar dokunan kullanıcı için **ikinci satır
açılıyordu** — geliştirme sırasında test yakaladı.

**Bitti sayılma ölçütü:** ✅ 150 m'den 201, 1 km'den 409 + mesafe; check-in sonrası
**konum göndermeden** yazılan yorum doğrulanıyor; tekrar check-in yeni satır açmıyor ve
süreyi uzatmıyor; #23'ün dört testi geçiyor.

## #47 — QR imzası ve işletme QR'ı 🟡⭐⭐ ✅

`shared/qr_sign.py` — `lezzetkapisi://checkin?b=<id>&sig=<HMAC-SHA256>`.
Sır `QR_SIGNING_SECRET`, `INTERNAL_TOKEN`'dan **ayrı**: biri servisler-arası güven,
diğeri son kullanıcıya ulaşan bir veri; birinin sızması diğerini düşürmemeli.
Karşılaştırma `compare_digest` (`shared/internal_auth.py` deseni).

QR **görselini mobil çizer** (ZXing core); backend yalnız imzalı metni döner — sunucuya
görsel üretme yükü bindirmek yeni bağımlılık + şablon işi demekti.

**Bitti sayılma ölçütü:** ✅ işletme QR'ını görüp paylaşabiliyor; sahte imza 403;
başka işletmenin QR'ı burada geçmiyor; geçerli QR + konum kademe 2 veriyor.

## #48 — Puanı doğrulamaya bağla 🟡⭐⭐ ✅

`verification_level SMALLINT` (0 doğrulanmamış · 1 konum · 2 QR+konum) — iki boolean
yerine tek sıralı sütun: `> 0` = sayılır, `DESC` = sıralama, üçüncü kademe eklenirse
şema değişmez.

**Kademe YAPIŞKAN (`GREATEST`).** Kullanıcı oy hakkını orada bulunarak kazandı; üç gün
sonra 5'i 3'e çekmesi aynı ziyaretin dürüst düzeltmesidir. Yapışkan olmasaydı işletmenin
ortalaması, kullanıcı hiçbir şey yapmadan **yalnızca takvim ilerlediği için** değişirdi —
bunu ne kullanıcıya ne jüriye açıklayabilirdik. Ayrıca "puanını düzeltirsen sesin kısılır"
gibi ters bir teşvik doğardı.

**İki takım sayaç.** `average_star`'ın **anlamı değişmedi** (tüm oylar); üstüne yazsaydık
chatbot RAG'i, curated `top_rated` rafı ve #12 paneli sessizce başka bir sayı okumaya
başlardı. Hangisinin gösterileceğine router karar veriyor (`_guven_bindir`).

**Rating Worker'ın kodu DEĞİŞMEDİ** — zaten değer hesaplamıyor, sahibin `recompute-stats`
ucunu çağırıyor. Değişen tek şey o uçtaki SQL: `FILTER (WHERE verification_level > 0)`.
`FILTER` yalnız bir toplama koşulu olduğu için idempotent baştan-hesap deseni korundu.

**Eşik (`TRUST_MIN_VERIFIED = 3`).** Eşiksiz kural, 1 doğrulanmış 5 yıldızın 40 gerçek oyu
gölgeleyip "5.0" göstermesine izin verirdi — doğrulamayı güven aracı olmaktan çıkarıp
**yeni bir manipülasyon aracına** çevirirdi.

**Bitti sayılma ölçütü:** ✅ 1 doğrulanmış (5) + 1 doğrulanmamış (1) → `average_star = 3.0`
**ve** `average_star_verified = 5.0`; recompute 2× çağrıda sayaçlar aynı; eşik altı
`unverified`, üstü `verified`; mevcut ortalamalar değişmedi.
**Canlıda ölçüldü** (2026-08-22, compose yığını): `count_star=2, average_star=3,
count_star_verified=1, average_star_verified=5`.

## #49 — Menü tarafı ve kötüye kullanım frenleri 🟡⭐ ✅

Menu servisi konuma erişemez → mevcut internal köprü (`internal/active-check-in`).
Uç **boolean değil kimlik** döner: kota `check_in_id` üzerinden sayılıyor ve "bu yorumu
hangi ziyaret yetkilendirdi" denetim izi ancak id ile mümkün.

**FAIL-OPEN yazmada, FAIL-CLOSED rozette** — bu fazın en önemli güvenlik kararı:

| Soru | Karar | Gerekçe |
|------|-------|---------|
| Business kapalıyken yorum kaydedilsin mi? | **Evet** | Bir servisin kesintisi, kullanıcının yazdığı içeriği kaybetmeyi haklı çıkarmaz |
| Doğrulanmış sayılsın mı? | **Hayır** | Fail-open olsaydı saldırı tarifi hazırdı: *internal ucu tıka → her şey doğrulanır*. **Kalkanı devre dışı bırakmanın yolu, kalkanı zorlamak olamaz** |

**Kota menu_db'de sayılıyor** — sayılacak şey (menü oyları) orada. Business servisi kotayı
bilmez, yalnız `check_in_id`'yi verir. Sayaç yerine **kimlik kümesi** (`DISTINCT menu_id`):
menü oyu upsert olduğu için kullanıcı aynı yemeğin puanını değiştirince kota tekrar
tüketilmemeli.

Frenler: yarıçap 150 m · bekleme 5 dk (`usable_from` — "önünden geçerken dokunma"yı keser)
· kota 5 öğe · hız sınırı 10/saat · `is_mock` ve `accuracy_m > 100` → 409 · kendine
check-in yasak.

**Kapsam dışı (bilerek):** Play Integrity, IP-coğrafya, ivmeölçer profili, ML anomali
(zaten `⛔ ML sahte yorum tespiti` kararı var).

**Bitti sayılma ölçütü:** ✅ aktif ziyaretle menü yorumu doğrulanıyor; business kapalıyken
201 ama kademe 0; kota aşımında 6. öğe kaydediliyor ama doğrulanmıyor; aynı yemeğin puanı
değişince kota tekrar tüketilmiyor.

## #50 — Mobil akış 🟡⭐⭐ ✅

`CheckInKarti` işletme sayfasında "Puanlar & Yorumlar" başlığının hemen altında (header'a
konmadı: header kimlik alanı; ayrı ekran yapılmadı: sayfa tek LazyColumn).

**Kamera izni GEREKMİYOR:** ML Kit **Google Code Scanner** taramayı Play Services'in kendi
sürecinde yapıyor. ZXing'in tarayıcısı reddedildi — `CAMERA` izni + kendi activity'si +
önizleme yaşam döngüsü demekti. ZXing yalnız QR **çizmek** için kullanılıyor.

`rememberKonumAlici` **değiştirilmedi**; yanına `rememberKonumDetayAlici` eklendi. O
yardımcının tüm sözleşmesi "konum zorunlu değil" üzerine kurulu ve iki çağıranı buna
güveniyor; parametreleştirmek onların davranışını sessizce kaydırırdı.

Rozet renkleri: doğrulanmamış **gri, kırmızı değil** — "doğrulayamadık" demek "bu yalan"
demek değildir.

**Bitti sayılma ölçütü:** 🔄 kod tamam, `assembleDebug` BUILD SUCCESSFUL; **gerçek cihaz
testi kullanıcıda**.

## Dürüstlük notu (raporda ve UI'da aynen kalacak)

> Bu mekanizma sahteciliği **imkânsız kılmaz**, **maliyetini artırır**. 100 sahte yorum
> yazmak için 100 kez o adrese gitmiş olmak gerekir.
