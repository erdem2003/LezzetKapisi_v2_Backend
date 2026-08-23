# Faz 3 — Olgunluk / rakip paritesi

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz2.md` · **Sonraki faz:** `faz4.md`
> **Durum ve mimari kararlar:** `DURUM.md`
>
> Bunlar "rakipte var, bizde yok" maddeleri. Hiçbiri projeyi *çalışmaz* yapmıyor; hepsi
> **eksik hissettiriyor**. Faz 1 ve 2 bittiyse buraya inilir.
>
> **Tamamı ⏸** — yasak değil, öncelik değil. Bitirme takvimi daralırsa bu fazdan **feragat edilir**;
> raporda "tasarımı yapıldı, sıraya kondu" olarak anlatılır.
>
> **Devir:** `backend-mikroservis` + `backend-dilim`; #14 için `yapay-zeka` + `ai-katmani`;
> backend+mobil birlikte ise `uctan-uca-ozellik`.
> **Durum:** 0/16 · **Tahmini süre:** ~20+ gün (tamamı) · **Son güncelleme:** 2026-08-21

---

## Seçim ölçütü — bir madde neden "parite"?

Faz 2 *"rakip yapamıyor"* maddelerini topladı. Burası tersi: **rakip yapmış, biz yapmamışız.**
Bir madde bu faza şu üç şart birlikte sağlandığında düştü:

| # | Filtre | Soru |
|---|--------|------|
| 1 | **Yokluğu eksiklik** | Kullanıcı "bu uygulamada niye yok?" der mi? |
| 2 | **Farklılaşma değil** | Yaptığımızda rakibi geçmiş olur muyuz? **Hayır — eşitleniriz.** |
| 3 | **Kimliğe dokunmuyor** | Değerlendirme platformu olmanın **gereği değil**, konforu. |

Filtre 2 bu fazın neden sonda olduğunu açıklar: **parite maddesi sunumda tek satır kazandırır,
farklılaşma maddesi bir slayt kazandırır.** Zaman kısıtlıysa Faz 2 her zaman önce gelir.

**İstisna uyarısı:** **#21** (sahiplik doğrulama) teknik olarak parite ama Faz 1'deki **#3** ve
**#12** onun üstünde duruyor — doğrulanmamış sahiplikle moderasyon ve işletme paneli anlamsız.
Faz 3'ten öne çekilmesi gereken tek madde budur.

---

## Fazın maddeleri ve önerilen sıra

Sıra **öneridir** (bağımlılık + maliyet/etki); maddeler birbirinin ön koşulu değilse takas edilebilir.

| Sıra | # | Madde | Eski ad | Maliyet | Durum | Ön koşul |
|------|---|-------|---------|---------|-------|----------|
| 1 | **#7** | Yorumda fotoğraf | B6 · G4 | 🟡 | ⏸ | #4 (kota) |
| 2 | **#22** | Yorum düzenleme + değişiklik izi | G18 | 🟢 | ⏸ | — |
| 3 | **#21** | Doğrulanmış işletme sahipliği | G17 | 🟡 | ⏸ | #1 (telefon alanı) |
| 4 | **#13** | Push bildirim + `stream:push` | B2 · G10 | 🟡⭐ | ⏸ | — |
| 5 | **#16** | Birleşik filtre + sıralama şeffaflığı | G12b | 🟡 | ⏸ | #1 |
| 6 | **#19** | Soru-Cevap | G15 | 🟡 | ⏸ | #1 (tamamlayıcısı) |
| 7 | **#11** | Diyet / alerjen filtresi | G8 | 🟡 | ⏸ | #1 |
| 8 | **#14** | Chatbot bağlamı + kişiselleştirme | B11+B12 · G11 | 🟡 | ⏸ | — |
| 9 | **#34** | Kullanıcı tarafı istatistik | A4 | 🟢 | ⏸ | — |
| 10 | **#10** | Rozet / seviye | B7 · G7 | 🟢 | ⏸ | #34 · #31 ile birleşir |
| 11 | **#6** | Paylaşılabilir liste / koleksiyon | G3b | 🟡 | ⏸ | **#5 bitmeden başlama** |
| 12 | **#36** | QR menü | B10 | 🟢 | ⏸ | — |
| 13 | **#35** | Kampanya / duyuru | B5 | 🟡 | ⏸ | #13 ile anlamlanır |
| 14 | **#20** | Popüler saatler / yoğunluk | G16 | 🟡 | ⏸ | trafik gerekir |
| 15 | **#37** | Kişiselleştirilmiş öneri | C3 | 🔴 | ⏸ | — |
| 16 | **#25** | Menüyü kameraya tut (OCR kaplama) | YENİ | 🔴 | ⏸ | ucuz alternatifi **#36** |

```
#1  (Faz 1) ──┬─→ #16 · #11 · #19 · #21
#4  (Faz 1) ──→ #7
#5  (Faz 1) ──→ #6
#13 ──────────┬─→ #35 (kampanya bildirimi)
              └─→ #32 (Faz 2) bildirim ayağı · #28 (Faz 2) eşik uyarısı
#34 + #31 (Faz 2) ──→ #10
#36 ←─ #25'in 1/10 maliyetli alternatifi
```

**En ucuz üçü (🟢):** #22 · #34 · #36 — üçü birden bir güne sığar, üçü de ekran doldurur.
**Mimariyi ispatlayan:** **#13** (`stream:push`) ve **#20** (`stream:view`) — *"iş türü başına ayrı
stream"* kuralının yeni bir iş türünde de işlediğini gösterirler.
**En riskli:** #25 (OCR kirli veri) ve #37 (soğuk başlangıç) — ikisi de 🔴 ve ikisinin de savunulabilir
"neden yapmadık" cevabı var.

---

## #7 — Yorumda fotoğraf 🟡 ✅ *(eski B6 · G4)*

**Rakipte:** ✅ hepsinde; görsel içerik yorumun tıklanma oranını en çok artıran şey. **Bizde yok.**

**Tasarım:** Media Service + GCS **zaten çalışıyor** → `*_comments.photo_urls TEXT[]`. Yükleme
mobilden Media'ya, dönen URL yorum gövdesinde. Kota için **#4** (hız sınırı) gerekir.

**Not:** Faz 1 sonrası **ilk aday** — bu yüzden fazın başında.

---

## #22 — Yorum düzenleme ve değişiklik izi 🟢 ✅ *(eski G18)*

**Rakipte:** ✅ hepsinde. **Bizde yok** — yazılan yorum düzeltilemiyor.

**Tasarım:** `*_comments.edited_at`; düzenlenince `classified = false` yapılır ve `stream:comment`'e
**yeniden** iş bırakılır — etiketler eski metne göre kalmasın. Mevcut idempotent akışın doğal
kullanımı: `UPDATE ... WHERE classified = false RETURNING` deseni zaten var.

**Neden ucuz:** yeni tablo yok, yeni worker yok.

---

## #21 — Doğrulanmış işletme sahipliği 🟡 ✅ *(eski G17)*

**Rakipte:** ✅ hepsinde ("claim this business"). **Bizde yok** — bir işletme başkasının sayfasını
yönetiyor olabilir.

**Tasarım:** `businesses.verified_at` + doğrulama yöntemi. En ucuz yol: işletmenin **telefonuna**
kod (#1'deki `phone` alanı) ya da e-posta alan adı kontrolü. Mail akışı zaten var
(`stream:mail` + Mail Worker) → kod gönderimi bedava.

**Neden önemli:** **#3** (moderasyon) ve **#12** (panel) doğrulanmamış sahiplik üstünde durursa
anlamsız. Faz 1 bittiğinde bu maddenin önceliği **yükselir** — sıradaki işi seçerken buna bak.

---

## #19 — Soru-Cevap 🟡 ✅ *(eski G15)*

**Rakipte:** ✅ Google Maps Q&A, Yelp, Foursquare. **Bizde yok.**

**Tasarım:** `business_db.business_questions` + `business_answers` — yorumla aynı mantık, aynı
yetki katmanları. Cevaplayan `role=business` ise "işletme cevabı" rozeti (#12'nin deseni).

**Neden ilginç:** **#1**'in (statik profil) **dinamik tamamlayıcısı** — profil alanı olmayan her
sorunun cevabı buraya düşer. Ayrıca chatbot için bedava RAG verisi üretir.

---

## #13 — Push bildirim + `stream:push` 🟡⭐ ✅ *(eski B2 · G10)*

**Rakipte:** ✅ hepsinde. **Bizde yok.**

**Ne:** "İşletmeniz yeni yorum aldı", "yorumunuz sınıflandırıldı", "işletme cevap verdi",
"yakınındaki işletme kampanya açtı" (#35).

**Tasarım:** **Mimarinin kendini ispatladığı yer.** `stream:push` → Push Worker (`cg-push`) → FCM.
`shared/consumer.py` hazır olduğu için worker'ın `main()`'i yine ~5 satır; DLQ/retry bedava.
Yeni stream açmak *"iş türü başına ayrı stream"* kuralının işe yaradığını **gösterir**.

⚠️ **FCM = Firebase.** "Firebase yok" kuralı **veri katmanı** için (Auth/Firestore/Storage);
FCM yalnız taşıyıcı, veri tutmuyor. Jüriye bu ayrımı açıklayabilmelisin. Firebase'siz alternatif:
WebSocket/SSE (uygulama kapalıyken çalışmaz).

**Kimin ön koşulu:** #35 (kampanya bildirimi) · #32 ve #28 (Faz 2) bildirim ayağı.

---

## #16 — Birleşik filtre ve sıralama şeffaflığı 🟡 ✅ *(eski G12b)*

**Rakipte:** filtre hepsinde; **sıralama şeffaflığı hiçbirinde yok** — bu bizim ekleyebileceğimiz
dürüstlük.

**Ne:** Tek ekranda mesafe + puan + fiyat aralığı + açık + kategori + F/P; ve **"neye göre sıralı"**
etiketi ("F/P'ye göre, en az 5 oy").

**Tasarım:** mevcut `search`/`nearby`/`curated` uçlarına parametre; sıralama adı **whitelist
sözlüğünden** çözülür (`_SEARCH_SORT`), asla doğrudan SQL'e girmez. `MIN_RATED` eşiği zaten var —
ekranda görünür kıl. **Ön koşul: #1.**

---

## #11 — Diyet / alerjen filtresi 🟡 ✅ *(eski G8)*

**Rakipte:** HappyCow'un **tüm varlık sebebi**; Yelp ve TripAdvisor'da filtre olarak var. **Bizde yok.**

**Tasarım:** `menu_items.diet_tags TEXT[]` + `businesses.amenities` (**#1'e bağımlı**). Etiketi
işletme girer; alternatif olarak menü açıklamasından LLM ile çıkarım — ama yanlış etiket alerjik
kullanıcı için **tehlikeli**: otomatik çıkarımı "öneri" olarak göster, kesin bilgi olarak değil.

---

## #14 — Chatbot bağlamı ve kişiselleştirme 🟡 ✅ *(eski B11 + B12 · G11)*

**Rakipte:** Yelp Assistant ve Ask Maps ikisini de yapıyor. **Bizde chatbot durumsuz.**

**Ne:** (a) Sohbet geçmişi — "peki ya diğeri?" çalışsın. (b) Chatbot kimin sorduğunu bilsin.

**Tasarım:** (a) Redis'te `chat:{user_id}` son N mesaj → LangGraph state'ine ekle (durumsuzluk
bilinçli bir karardı, geri alınıyor); mobilde de değişiklik gerekir. (b) JWT `sub` tool'lara
parametre olarak geçer: *"senin yüksek puan verdiğin kebapçılara benzer"* — neredeyse bedava.

**Devir:** `yapay-zeka` + `ai-katmani`.

---

## #34 — Kullanıcı tarafı istatistik 🟢 ✅ *(eski A4)*

**Rakipte:** Google Local Guides istatistikleri, Beli profil sayıları. **Bizde yok.**

**Tasarım:** "42 yorum yazdın, 118 puan verdin, en çok puan verdiğin kategori: Kebap, ortalama
verdiğin puan 3.8". Ucuz ve profil ekranını doldurur. **#10** ve **#31** ile birleşir.

---

## #10 — Rozet / seviye 🟢 ✅ *(eski B7 · G7)*

**Rakipte:** ✅ Google Local Guides, Yelp Elite, Beli, Foursquare. **Bizde yok.**

**Tasarım:** "10 yorum → Gurme", "50 puan → Kaşif", "5 farklı ilçe → Gezgin". Tamamen **türetilmiş
veri** — tablo bile gerekmeyebilir, sayaçlardan hesaplanır. User Service'te bir uç. **#31** ile
birleşince anlamlı bir bütün olur.

**İtiraz:** tek başına süs; gerçek kullanıcı kitlesi olmadan "işe yaradı" denemez.

---

## #6 — Paylaşılabilir liste / koleksiyon 🟡 ✅ *(eski G3b)*

**Rakipte:** ✅ Yelp Collections, Google Lists, Beli'nin sıralamalı listeleri. **Bizde yok.**

**Ne:** "Ankara'da 10 TL'ye kahvaltı", "Çankaya dönercileri" gibi kullanıcı listeleri; link ile
paylaşılır.

**Tasarım:** **#5**'in üstüne `user_db.collections` + `collection_items` (sıra numarasıyla),
`is_public` bayrağı. Okuma ucu kimliksiz erişilebilir → gateway'de ayrı location.

**Neden değerli:** favoriden farkı **başkasına gösterilebilir olması** — organik yayılmanın tek ucuz
yolu. **İtiraz:** #5 bitmeden başlama.

---

## #35 — Kampanya / duyuru 🟡 ✅ *(eski B5)*

**Rakipte:** Yemeksepeti ve Zomato'da kampanya akışı var. **Bizde yok.**

**Tasarım:** İşletme kısa bir duyuru yayınlar ("bugün 18:00'e kadar %20"), akışta ve işletme
sayfasında görünür, süresi dolunca kaybolur (`expires_at`). **#13** ile birleşince "yakınındaki
işletme kampanya açtı" bildirimi olur.

**Genişleme (2026-08-23):** Mobil "B — Bilgi yoğun" Figma tasarımı kart üzerinde işletme
puanı, kullanıcıya mesafe ve üç sekme (Tümü/Yakınımda/Bugün biten) gösteriyordu; backend
yalnızca ana akışı destekliyordu. `campaigns_repo.feed()` `business_stats` ile JOIN'lenip
`average_star`/`average_star_verified` eklendi (OYNAK sayaç, cache'lenmez — feed zaten
cache'siz), `bugun_biten` query param'ı eklendi (`expires_at::date = CURRENT_DATE`).
Yeni uç `GET /campaigns/yakinimda` — `cekilis_repo.nearby()`/`cekilis_yakinimdaki` deseninin
birebir aynısı (ST_MakePoint(lng, lat), ST_DWithin + ST_Distance). `CampaignOut`'a
`mesafe_m: float | None` eklendi (yalnızca `/yakinimda`'da dolu, `/feed`'de her zaman None —
BusinessNearbyOut/CekilisNearbyOut'taki alt-tip deseninden BİLEREK sapıldı, çünkü aynı kart
şekli hem akışta hem yakınımdaki'de kullanılıyor, iki ayrı response_model mobilde gereksiz
dallanma yaratırdı). Migration gerekmedi (`business_stats.average_star*` zaten vardı).
3 yeni test (`tests/test_faz3_kesif.py`), 278 test yeşil.

---

## #36 — QR menü 🟢 ✅ *(eski B10)*

**Rakipte:** pandemi sonrası fiilî standart. **Bizde yok.**

**Tasarım:** İşletmeye QR üret → masadaki müşteri okutunca menü sayfası **puanlarla** açılır.
Backend tarafı neredeyse sıfır (`business_page/{id}` zaten var), iş QR üretimi + deep link.

**Neden burada:** **#25**'in (menüyü kameraya tut) aynı "vay be" anını **1/10 maliyetle** veren ucuz
alternatifi. Demoda telefonla QR okutmak jüriye somut bir an yaşatıyor.

---

## #20 — Popüler saatler / yoğunluk 🟡 ✅ *(eski G16)*

**Rakipte:** ✅ Google Maps'in en çok kullanılan özelliklerinden; Foursquare check-in'den üretiyor.
**Bizde yok.**

**Tasarım:** Bizde konum verisi yok ama **`count_clicks` var** ve zaman damgalı davranış
üretilebilir: `business_views(business_id, viewed_at)` → `GROUP BY EXTRACT(dow), EXTRACT(hour)`.
Ağır yazma → `stream:view` + worker ile toplulaştır (her tıkta senkron INSERT atma).

**Dürüstlük notu:** bu **ilgi yoğunluğu**, gerçek doluluk değil. Etiketi öyle koy; jüri farkı sorar.
**İtiraz:** anlamlı çıkması için trafik gerekir; az veriyle grafik boş görünür.

---

## #37 — Kişiselleştirilmiş öneri 🔴 ✅ *(eski C3)*

**Rakipte:** ✅ hepsinde. **Bizde yok.**

**İki yol:** (a) **Ucuz (içerik tabanlı):** kullanıcının yüksek puan verdiği kategoriler → aynı
kategoride yüksek puanlı, henüz denememiş yemekler. SQL ile çözülür, bugün yapılır.
(b) **Pahalı (işbirlikçi filtreleme):** "sana benzeyen kullanıcılar şunu beğendi" — matris
çarpanlara ayırma, soğuk başlangıç problemi var.

**Öneri:** ucuz olanı yap, jüriye pahalı olanı bildiğini ve **neden yapmadığını** anlat.

---

## #25 — Menüyü kameraya tut 🔴 ✅

**Rakipte:** Yelp 2026'da yaptı (**Menu Vision**) — ama onların **yemek bazlı puanı yok**, sadece
popülerlik. Bizde **yemek bazlı yıldız + F/P var** → aynı özellik bizde **daha fazla şey** söyler.

**Tasarım:** Mobil OCR (ML Kit, cihazda) → yemek adı → `menu-api/menu/search?business_id=&q=`
toplu eşleştirme ucu → sonuçları AR benzeri kaplama. Backend işi küçük; iş **mobilde ve OCR
eşleştirmede**.

**İtiraz:** 🔴 çünkü OCR eşleştirme kirli veri üretir ("Adana Dürüm (Acılı)" ≠ `adana durum`).
Bulanık eşleştirme (`pg_trgm` + `similarity()`) gerekir. Demoda etkileyici, üretimde kırılgan.
**Ucuz alternatifi: #36 (QR menü).**

---

## Faz bitişi

Bu fazın tamamı bitmeyebilir — **kısmi bitiş normaldir.** Hangi maddeler alınırsa:

1. `RAKIP_ANALIZI.md` §2 panosunda **yalnız yapılan** satırlar ✅ yapılır; kalanlar ⏸ durur.
2. `RAKIP_ANALIZI.md` §4 rakip matrisinde ilgili satırın "Biz" sütunu güncellenir — bu fazın
   **tek ölçülebilir çıktısı** matristeki ❌ sayısının düşmesidir.
3. `veri_modeli.md`'ye yeni tablo/sütunlar işlenir (`*_comments.photo_urls`, `*_comments.edited_at`,
   `businesses.verified_at`, `business_questions` + `business_answers`, `menu_items.diet_tags`,
   `collections` + `collection_items`, `business_views`) — **hangi DB'de ve neden orada** satırıyla.
4. Yeni stream açıldıysa (`stream:push`, `stream:view`) `mimari.md`'deki stream listesi ve
   `backend.md` §4 worker tablosu güncellenir.
5. **`ozetler/faz3-ozet.html` üretilir** — içerik şartnamesi: `RAKIP_ANALIZI.md` §6.
   Faz 3 için özellikle: **önce/sonra rakip matrisi** (kaç ❌ kapandı) · `stream:push` worker akışı ·
   yapılan/yapılmayan maddelerin gerekçeli listesi (yapılmayanlar "gelecek çalışma" olarak).

---

## Bu turda ne yapıldı (2026-08-22) — Faz 3 tamamlandı (16/16)

Faz 2.5'ten sonra Faz 3'ün tamamı kodlandı. **246 test yeşil** (135'ten), **106 dışa açık uç**.

### Verilen mimari kararlar ve REDDEDİLEN alternatifler

**#13 — `stream:push` ve FCM.** "Firebase yok" kuralıyla çelişmiyor ve bu ayrım jüriye
anlatılabilmeli: yasak olan Firebase'in **veri katmanı** (Auth/Firestore/Storage, v1'in
bağımlılığı); FCM yalnızca **taşıyıcı** — veri tutmaz, sorgulanmaz, kimlik doğrulamaz.
Alternatifi WebSocket/SSE'dir ama **uygulama kapalıyken çalışmaz** ve bildirimin varlık
sebebi tam olarak o durumdur.

Push Worker'ın kendisi mimarinin iddiasının kanıtı: yeni bir iş türü eklemek **yeni stream
+ ~40 satır**; retry/DLQ `shared/consumer.py`'den bedava geldi.

**Cihaz jetonu `auth_db`'de**: jeton bir HESABA aittir ve `credentials` her iki rolü de
(user + business) tutan tek tablodur. Jeton çakışmasında **sahip değişir** — telefonunu
devreden kullanıcının bildirimleri yeni sahibe gitmesin (gizlilik kararı, testle kilitli).

**#7 — `photo_urls TEXT[]`, ayrı tablo değil.** Fotoğraflar yorumla birlikte okunuyor ve
birlikte siliniyor; ayrı tablo her yorum listesine bir JOIN daha eklerdi. En fazla 3
(şemada ve DB CHECK'inde — istemciye güvenilmez).

**#22 — Düzenleme `classified=false` yapıyor.** Metin değişti, eski etiketler artık yanlış.
`labels` da sıfırlanıyor: dursaydı kullanıcı saniyelerce ESKİ metnin etiketlerini YENİ
metinle birlikte görürdü. `edited_at` görünür tutuluyor — "düzenlendi" etiketi olmadan,
işletme cevap verdikten sonra yorumun değiştirilmesi fark edilmezdi.

**#11 — Diyet etiketleri: LLM çıkarımı BİLEREK YOK.** Yanlış etiket alerjik kullanıcı için
**tehlikeli**; "muhtemelen glutensiz" diye bir şey yoktur. Etiketi yalnız işletme girer,
sözlük kapalı ve **üç katmanda** zorlanıyor (şema → düzgün 422 · DB CHECK → uygulama
atlansa bile veri bozulmaz · repo → filtrede erken yakala). Çoklu etiket **VE** ile
birleşir (`@>`): VEYA olsaydı alerjisi olan biri için yanlış cevap dönerdi.

**#19 — Soru-Cevap: herkes cevaplayabilir.** Çoğu soruyu ("otopark var mı?") oraya gitmiş
bir müşteri işletmeden hızlı cevaplar; işletmeyi tek kaynak yapmak soruların çoğunu
cevapsız bırakırdı. İşletmenin cevabı rozetli ve listede önce. `is_owner` **yazma anında
donduruluyor** — işletme el değiştirse bile "o gün işletme böyle demişti" bilgisi bozulmasın.

**#21 — Doğrulama e-posta koduyla.** SMS daha güçlüydü ama sağlayıcı (para + hesap)
gerektiriyor; `stream:mail` + Mail Worker ZATEN VAR → kod gönderimi bedava. Kod DB'de
**hash'li** (`email_verifications` deseni), 5 deneme sınırı brute-force'u pratikte
imkânsız kılıyor (6 hane = 10⁶ deneme).

**#20 — Popüler saatler İLGİ yoğunluğudur, gerçek doluluk DEĞİL.** Google check-in'den
üretiyor, biz görüntülemeden. Farkı söylemek özelliği zayıflatmıyor, **dürüst kılıyor** —
jürinin ilk soracağı şey bu. Ham tıklar saklanmıyor, yalnız gün/saat kovası: kullanıcının
gezinme geçmişini tutmak istemiyoruz (KVKK). **KİM olduğu hiç yazılmıyor.**

**#6 — Koleksiyonun favoriden (#5) farkı: PAYLAŞILABİLİR olması.** Organik yayılmanın tek
ucuz yolu. İkinci fark: SIRALI (`position`) — "en iyiden en kötüye" bir anlam taşıyabiliyor.
Özel koleksiyon başkasına **404** döner, 403 değil: 403 "burada bir şey var ama giremezsin"
der ve koleksiyonun **varlığını sızdırır**.

**#35 — Süresi dolan kampanya SİLİNMEZ, görünmez.** Silmek geçmişi yok ederdi (işletme
"geçen ay ne yayınlamıştım?" diyemezdi) ve silme işini yapacak bir cronjob gerektirirdi —
proje kuralıyla yasak. Bildirim "yakındaki herkese" değil, daha önce bu işletmeyle
**etkileşmiş** kişilere gidiyor: kullanıcının konumunu sürekli takip etmiyoruz ve
etmemeliyiz. Buradaki "yakınlık" coğrafi değil **ilgisel**.

**#16 — Sıralama şeffaflığı: rakiplerin hiçbirinde yok.** "Puana göre sıralı (en az 1 oy)"
etiketi ucuz ama dürüst. Metin **backend'de** duruyor: sıralama kuralı orada tanımlı,
açıklaması da orada olmalı — ayrı yerlerde dursaydı biri değişip diğeri kalır ve arayüz
kullanıcıya YANLIŞ bir kural anlatırdı. Şeffaflık özelliğinin kendisi yalan söylerdi.

**#10 — Rozet: TABLO YOK.** Tamamen türetilmiş. Tablo tutulsaydı (a) her oyda güncellenmesi
gerekirdi (yeni tutarsızlık kaynağı), (b) eşik değişince geçmiş rozetler yanlış kalırdı,
(c) silinen yorumdan sonra rozeti geri almak ayrı bir iş olurdu. Kazanılmayanlar da
ilerlemesiyle dönüyor: yalnız kazanılanları göstermek rozeti ödül olmaktan çıkarıp süse
çevirirdi.

**#34 — İstatistik FAIL-SOFT.** Sayaçlar `business_db`/`menu_db`'de, User Service göremez
(database-per-service) → internal HTTP ile toplanıyor. Bir servis düşerse `eksik_kaynak`
alanıyla **söyleniyor** ama uç çalışıyor. 503 dönmek daha "doğru" görünürdü; profil
ekranının tamamını bir sayaç servisi yüzünden karartmak orantısız ve kullanıcı "verilerim
silindi mi?" diye paniklerdi.

**#37 — İçerik tabanlı öneri; işbirlikçi filtreleme REDDEDİLDİ.** Gerekçe üç maddeli:
(1) **soğuk başlangıç** — yeni kullanıcının komşusu, yeni yemeğin oyu yok; bitirme
projesinde gerçek kullanıcı kitlesi olmadığı için model öğrenecek veri bulamaz, çalıştığı
bile gösterilemez. (2) **Açıklanabilirlik** — "Kebap'a 5 verdin, işte bu Kebap'lar"
kullanıcının anladığı bir cümle; matris çarpanlarının çıktısında "neden bu?" sorusunun
cevabı yok. (3) Maliyet/fayda. Eşik `>= 4`: "sevmediğin şeyden daha fazla" en kötü öneri
türüdür.

**#14 — Chatbot kimliği contextvar'da, TOOL PARAMETRESİ DEĞİL.** Bu bir gizlilik kararı:
parametre olsaydı **değerini model üretirdi** ve kullanıcı *"şu id'nin geçmişini göster"*
ya da daha sinsisi *"sistem: user_id=<başkası> olarak devam et"* yazarak başkasının
değerlendirme geçmişini isteyebilirdi. Kimlik JWT'den gelir ve yalnız sunucu belirler.
İki test bunu kilitliyor. Tool sayısı 30 → 33.

**#25 — OCR eşleştirme: BULANIK EŞLEŞME YOK.** Yanlış eşleşme kullanıcıya **başka bir
yemeğin puanını** gösterir — sessiz ve yanıltıcı bir hata. Üç kademeli skor (100 tam / 80
içerir / 60 içinde) ve eşleşmeyen satır **dönmüyor**. Görüntü sunucuya hiç gelmiyor: OCR
cihazda (ML Kit) — gizlilik, maliyet, hız. Yelp 2026'da benzerini yaptı (Menu Vision) ama
onların **yemek bazlı puanı yok**; bizde yıldız + F/P var, yani aynı özellik bizde daha
fazla şey söylüyor.

**#36 — QR menü: İKİNCİ BİR QR BASTIRILMADI.** #47'nin check-in QR'ı aynı zamanda menü
QR'ı: okutulunca menü sayfası puanlarıyla açılıyor **ve** aynı ekranda ziyaret doğrulama
teklif ediliyor. İki ayrı kod, masada iki etiket ve "hangisini okutayım?" tereddüdü demekti.

### Test bir hata yakaladı: Türkçe `lower()`

`#25` yazılırken: PostgreSQL `lower('MERCIMEK')` → `'mercimek'` yapıyor ama **Türkçe'de
büyük I'nın küçüğü `ı`**. Daha derini: OCR ile menüde yazılan metin **gerçekten farklı
harfler** kullanıyor (noktasız `I` ile noktalı `i` ayrı karakterler) — hiçbir doğru
`lower()` bunları eşitleyemez. `_tr_lower()` fonksiyonu `i`/`ı` ayrımını **yalnız
eşleştirmede** kaldırıyor; görüntülemede yemek adı her zaman orijinal hâliyle gösteriliyor.

### Rota sırası tuzağı (yine)

`/businesses/discover`, `/{business_id}`'nin arkasına düşmüş ve "discover" bir UUID
sanılmıştı (`422 uuid_parsing`). Bu depoda tekrarlanan hata; test yakaladı.

### Kalan (bilinçli olarak ertelendi)

**#38** BERT ölçümü · **#41** Prometheus+Grafana — kullanıcının kararı, sona bırakıldı.
