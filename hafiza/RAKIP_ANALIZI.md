# Lezzet Kapısı v2 — Ana Yol Haritası

> **Bu dosya merkez panodur:** "sırada ne var, hangi madde hangi fazda, neyi neden yapmıyoruz,
> rakiplerde ne var bizde yok" sorularının cevabı burada.
> **Madde ayrıntıları faz dosyalarında; durum ve mimari kararlar `DURUM.md`'de.**

| Dosya | İçinde ne var |
|-------|----------------|
| **`RAKIP_ANALIZI.md`** (bu dosya) | Durum panosu · faz haritası · rakip matrisi · yapılmayacaklar · devir tablosu |
| `DURUM.md` | Şu an neredeyiz · tamamlananlar · mimari kararlar · outbox analizi · ortam notları |
| `faz0.md` | **Teslim edilebilirlik** (kritik yol): #F1–#F6 |
| `faz1.md` | **Pazarlıksız çekirdek**: #8 · #5 · #2 · #3 · #4 · #1 · #12 · #18 |
| `faz2.md` | **Farklılaşma**: #23 · #24 · #32 · #26 · #27 · #15 · #17 (+4 ⏸) |
| `faz3.md` | **Olgunluk / rakip paritesi**: 16 madde (tamamı ⏸) |
| `faz4.md` | **Mühendislik vitrini**: #38 · #39 · #40 · #41 · #42 · #43 · #44 · #45 |
| `faz5.md` | **Yönetim (Admin)**: #52 · #53 · #54 · #55 (+ #41'i devralır) |
| `faz6.md` | **Ürün Zekâsı + Admin Genişletmesi**: #56 · #57 · #58 · #59 |
| `faz7.md` | **Canlı Sinyal + Bildirim + Sesli Chatbot**: #60 · #61 · #62 |
| `faz8.md` | **Message Service — arkadaşlık + gerçek zamanlı sohbet**: #63 · #64 · #65 · #66 · #67 · #68 · #69 · #70 |
| `faz9.md` | **Admin paneli genişletmesi**: #71 · #72 · #73 · #74 · #75 |
| `faz10.md` | **Anlık doluluk + çalışan hesapları + izometrik salon**: #76 · #77 · #78 · #79 · #80 · #81 · #82 |
| `faz11.md` | **Masa rezervasyonu**: #83 · #84 · #85 · #86 · #87 |
| `faz12.md` | **"Nerede yesek?" grup kararı**: #30 (+ #88 ⏸ Chef rezervasyon) |

> **Birleştirme geçmişi (2026-08-21):** `current_state.md` (durum + kritik yol) ·
> `KESINLIKLE_EKLENECEKLER.md` (M1–M6 kararı) · `YAPILABILECEKLER.md` (fikir havuzu) ·
> masaüstündeki eski `RAKIP_ANALIZI.md` (rakip taraması + 33 öneri) → önce **bu dosyada**
> birleştirildi, sonra durum bilgisi `DURUM.md`'ye, madde ayrıntıları **`faz0.md`–`faz4.md`**'ye
> ayrıldı. Hiçbir içerik kaybolmadı; bu dosya artık yalnız **karar ve yönlendirme** taşıyor.
>
> **Hâlâ ayrı duran dosyalar:** `backend.md` · `mobil.md` (CLAUDE.md bunları `@` ile içe aktarır) ·
> `veri_modeli.md` (şema) · `mimari.md` (şema çizimi) · `rule.md` (çalışma kuralları) ·
> `legacy_analiz.md` (v1 arkeolojisi).

---

## 1. Nasıl kullanılır

**Durum kodları** (§2 panosundaki `Durum` sütunu):

| Kod | Anlamı |
|-----|--------|
| ✅ | Bitti, doğrulandı |
| 🔄 | Üstünde çalışılıyor |
| ⬜ | Sırada, karar verilmiş |
| ⏸ | Sonraya bırakıldı (yasak değil, öncelik değil) |
| ⛔ | Bilinçli olarak yapılmayacak (gerekçesi §5'te) |

**Maliyet işaretleri:** 🟢 yarım gün · 🟡 1–2 gün · 🔴 3+ gün · ⭐ jüri/sunum etkisi yüksek

**Güncelleme ritüeli:** bir madde bitince (a) §2 panosunda durumu ✅ yap, (b) maddenin **kendi faz dosyasındaki**
bölümüne tek satır sonuç notu ekle, (c) şema değiştiyse `veri_modeli.md`'yi güncelle,
(d) üstteki "son güncelleme" tarihini değiştir. Detaylı ritüel: `hafiza-senkron` skill'i.

**Numaralandırma:** maddeler `#1`–`#62` ile tek sırada (son madde `#62`, yeni boşluk `#63`'ten
devam eder). Eski kimlikler (`M1–M6`, `G1–G18`, `A/B/C/D` havuz kodları, `F2/F3`) her başlıkta
**eski ad** olarak korundu ki ajanlar ve skill'ler eski atıfları çözebilsin.

> ⚠️ **Eski `G1`/`G2` çakışması çözüldü:** kritik yoldaki `G1` (log) / `G2` (doküman) ile rakip
> boşluklarındaki `G1` (zengin profil) / `G2` (güven katmanı) **farklı şeylerdi**. Artık kritik
> yol `#F1–#F6`, özellikler `#1–#55`.

**Son güncelleme:** 2026-10-13 — Faz 13 backend+mobil commit edildi (5102324 · 29da09d), 631 test. Yasal metinler + kamerayla profil foto eklendi. Önceki: 2026-10-09 — Chef v1 kapandı (hız, oturum hafızası, öneri motoru, durum ekranları; telefonda doğrulandı, `chef-v2.md` §15–§20). Faz 12 #30 ✅ (bkz. `faz12.md`). Kalan her şey için Faz 13 eklendi.
Önceki: 2026-09-26 — Faz 10: #76–#82 tamamlandı — çalışan hesapları, anlık doluluk +
kuyruk + bekleme, izometrik salon (kat/bölüm, manzara, düzenleyici), haber ver, gerçek popüler
saatler, keşif rozeti + "şimdi sakin"/manzara filtresi, günlük rapor. Bkz. `faz10.md`.
Önceki: 2026-09-26 — Faz 9 (admin): #71–#75 tamamlandı — askıya alma, canlı istatistik,
şüpheli etkinlik uyarıları, sistem sağlığı + denetim kaydı; mobil 4 ekran. Bkz. `faz9.md`.
Önceki: 2026-09-25 — Faz 8: #63–#69 tamamlandı (mobil mesajlaşma dahil), #70 kısmen.
Önceki: 2026-09-17 — #41 (Prometheus+Grafana) tamamlandı; #52/#53 tamamlandı;
#54 kısmen (WebView panel render sorunu, kullanıcıyla kapsam dışına alındı, bkz. faz5.md);
Faz 6 (#56/#57/#58/#59) tamamlandı, bkz. faz6.md; Faz 7 (#60/#61/#62) tamamlandı, bkz. faz7.md.

**2026-09-25 — #69 mobil mesajlaşma BİTTİ:** Figma B alternatifleri Compose'a geçirildi, yerel compose + emülatörde uçtan uca denendi; tur 9 hata yakaladı (en ağırları: işletme anahtarı 500, mobil WebSocket hiç bağlanmıyordu, boş sohbette ilk mesaj yazılamıyordu). Hepsi düzeltildi; mesajlaşma testleri 72 yeşil. Kalan: #70 canlı Render + çok replica ölçümü. Bkz. `faz8.md` §#69.

**2026-09-25 — Faz 8 açıldı (message-service):** #63–#68 backend tarafında BİTTİ (yeni servis + yeni veritabanı `message_db`), #70 dağıtım dosyaları yazıldı (ölçüm kaldı), #69 mobil bekliyor. Bkz. `faz8.md`.

---

## 2. Durum panosu

> **İşaretler:** ✅ bitti ve doğrulandı · 🔄 kod bitti, doğrulama gerçek cihazda/kümede yapılacak ·
> ⬜ başlanmadı · ⏸ ertelendi · ⛔ kapsam dışı.
>
> Buradaki tablolar **yalnız durumu** gösterir. Bir maddenin ne olduğu, nasıl yapılacağı ve
> **bitti sayılma ölçütü** faz dosyasındadır (başlık sonundaki bağlantı).

### Faz 0 — Teslim edilebilirlik (KRİTİK YOL, her şeyin önünde) → `faz0.md`

| # | Madde | Maliyet | Durum |
|---|-------|---------|-------|
| **#F1** | Servisleri compose'a al *(eski F2)* | 🟢 | ✅ |
| **#F2** | dbmate'i akışa bağla *(eski F3)* | 🟢 2 saat | ✅ |
| **#F3** | Chatbot mobil ekranını gerçek cihazda dene | 🟢 | ✅ |
| **#F4** | Yapılandırılmış log + request-id *(eski G1)* | 🟢 | ✅ |
| **#F5** | README + doküman + OpenAPI *(eski G2)* | 🟢 2 saat | ✅ |
| **#F6** | GKE dağıtımı — k8s manifest'leri *(eski Faz 6)* | 🔴 | 🔄 |

### Faz 1 — Pazarlıksız çekirdek (eski M1–M6) → `faz1.md`

| # | Madde | Eski ad | Maliyet | Durum | Rakipte |
|---|-------|---------|---------|-------|---------|
| **#8** | NLP etiketlerini ürüne çıkar | M1 · G5 · A2 | 🟢⭐ | ✅ | **Hiçbirinde yok** — bizim üstünlüğümüz |
| **#5** | Favori / kaydetme | M4 · G3a · B1 | 🟢 | ✅ | Google Lists · Yelp Collections · Beli · HappyCow |
| **#2** | Yorum faydalılık oyu | M3a · G2a | 🟢 | ✅ | Yelp (Useful/Funny/Cool) · Google · TripAdvisor · Zomato |
| **#3** | Yorum bildirme + moderasyon | M3b · G2b · B8 | 🟡 | ✅ | Hepsinde |
| **#4** | Kullanıcı bazlı hız sınırı | M3c · G2c · D6 | 🟢⭐ | ✅ | Görünmez ama hepsinde |
| **#1** | Zengin işletme profili | M2 · G1 · B4 | 🟡⭐ | ✅ | **İstisnasız hepsinde** |
| **#12** | İşletme paneli: cevap + istatistik | M5 · G9 · A1+B3 | 🟡⭐ | ✅ | Yelp for Business · Google Business Profile |
| **#18** | Hesap silme (KVKK) | M6 · G14a · D4 | 🟡⭐ | ✅ | Hepsinde (yasal zorunluluk) |

### Faz 2 — Farklılaşma (bizi rakiplerden ayıran özgün maddeler) → `faz2.md`

| # | Madde | Eski ad | Maliyet | Durum | Rakipte |
|---|-------|---------|---------|-------|---------|
| **#23** | Konumla doğrulanmış yorum ("yerinde yazıldı") | YENİ | 🟡⭐⭐ | ✅ | **Yok.** Foursquare check-in yapıyor ama yoruma bağlamıyor |
| **#24** | Zam takibi + bölgesel fiyat endeksi | B9 | 🟡⭐⭐ | ✅ | **Hiçbirinde yok** |
| **#32** | Haftalık F/P şampiyonları | YENİ | 🟢⭐ | ✅ | Editoryal listeler var ama **elle** hazırlanıyor |
| **#26** | Sesli yorum | YENİ | 🟢⭐ | ✅ | **Yok** |
| **#27** | Etiket trendi + erken uyarı | A3 | 🟡⭐ | ✅ | **Yok** (etiket sayacı olmadığı için yapamıyorlar) |
| **#15** | Yorum özeti (LLM) | C1 · G12a | 🟢⭐ | ✅ | Google "Know before you go" · Yelp Assistant |
| **#17** | Fotoğrafla arama (YOLO'yu ürüne bağla) | C2 · G13 | 🟡⭐ | ✅ | Google Lens kısmen; yemek→işletme zinciri **kurulmamış** |
| **#28** | İşletmeye haftalık aksiyon kartı | YENİ | 🟡⭐ | ✅ | Veri veriyorlar; **ne yapması gerektiğini söylemiyorlar** |
| **#31** | Gastro-pasaport / ilçe fethi | YENİ | 🟢 | ✅ | Beli · Foursquare oyunlaştırıyor; coğrafi+kategorik ikisi birden yok |
| **#33** | Bütçe modu ("öğrenci modu") | YENİ | 🟢 | ✅ | Fiyat filtresi var; **kalıcı mod** olarak yok |
| **#30** | "Nerede yesek?" grup kararı | YENİ | 🟡 | ✅ Faz 12 | **Yok** |

### Faz 2.5 — Kademeli güven: ziyaret doğrulaması → `faz2.md`

> **Neden ayrı faz:** Faz 2 bitip Faz 3'e geçilirken sorulan "bir işletmeye herkes yorum
> atmasın, gerçekten orada yemek yiyen atsın" sorusundan doğdu. #23'ün (rozet) üzerine
> kurulur ve onu **kurala** çevirir: doğrulanmamış oy artık puana sayılmaz.

| # | Madde | Maliyet | Durum | Rakipte |
|---|-------|---------|-------|---------|
| **#46** | Konum check-in altyapısı (`check_ins`, 24 s pencere) | 🟡⭐⭐ | ✅ | **Yok** — Foursquare check-in yapıyor ama değerlendirmeye bağlamıyor |
| **#47** | QR imzası + işletme QR'ı (HMAC, sabit kod) | 🟡⭐⭐ | ✅ | **Yok** |
| **#48** | Puanı doğrulamaya bağla (iki takım sayaç + eşik) | 🟡⭐⭐ | ✅ | **Hiçbirinde yok** — asıl farklılaşma bu |
| **#49** | Menü tarafı + kötüye kullanım frenleri | 🟡⭐ | ✅ | — |
| **#50** | Mobil akış (QR okuma, "Buradayım", rozetler) | 🟡⭐⭐ | ✅ | — |

### Faz 3 — Olgunluk / rakip paritesi → `faz3.md`

| # | Madde | Eski ad | Maliyet | Durum | Rakipte |
|---|-------|---------|---------|-------|---------|
| **#7** | Yorumda fotoğraf | B6 · G4 | 🟡 | ✅ | Hepsinde |
| **#22** | Yorum düzenleme + değişiklik izi | G18 | 🟢 | ✅ | Hepsinde |
| **#21** | Doğrulanmış işletme sahipliği | G17 | 🟡 | ✅ | Hepsinde ("claim this business") |
| **#19** | Soru-Cevap | G15 | 🟡 | ✅ | Google Maps Q&A · Yelp · Foursquare |
| **#13** | Push bildirim + `stream:push` | B2 · G10 | 🟡⭐ | ✅ | Hepsinde |
| **#16** | Birleşik filtre + sıralama şeffaflığı | G12b | 🟡 | ✅ | Filtre hepsinde; **şeffaflık hiçbirinde yok** |
| **#11** | Diyet / alerjen filtresi | G8 | 🟡 | ✅ | HappyCow'un tüm varlık sebebi; Yelp/TripAdvisor'da filtre |
| **#14** | Chatbot bağlamı + kişiselleştirme | B11+B12 · G11 | 🟡 | ✅ | Yelp Assistant · Ask Maps ikisini de yapıyor |
| **#10** | Rozet / seviye | B7 · G7 | 🟢 | ✅ | Google Local Guides · Yelp Elite |
| **#20** | Popüler saatler / yoğunluk | G16 | 🟡 | ✅ | Google Maps'in en çok kullanılan özelliklerinden |
| **#6** | Paylaşılabilir liste / koleksiyon | G3b | 🟡 | ✅ | Yelp Collections · Google Lists · Beli |
| **#35** | Kampanya / duyuru | B5 | 🟡 | ✅ | Yemeksepeti · Zomato |
| **#36** | QR menü | B10 | 🟢 | ✅ | Yaygın; bizde yok |
| **#34** | Kullanıcı tarafı istatistik | A4 | 🟢 | ✅ | Google Local Guides istatistikleri · Beli |
| **#37** | Kişiselleştirilmiş öneri | C3 | 🔴 | ✅ | Hepsinde |
| **#25** | Menüyü kameraya tut (OCR kaplama) | YENİ | 🔴 | ✅ | Yelp Menu Vision (2026) — ama yemek bazlı puanları yok |

### Faz 4 — Mühendislik vitrini (jüri tarafı) → `faz4.md`

| # | Madde | Eski ad | Maliyet | Durum |
|---|-------|---------|---------|-------|
| **#38** | BERT modelinin ölçümü (F1 / precision / recall) | C5 | 🟢⭐ | ✅ |
| **#39** | CI/CD — GitHub Actions | D1 | 🟢⭐ | ✅ |
| **#40** | Yük testi (p95, cache A/B, worker hızı) | D2 | 🟢⭐ | ✅ |
| **#42** | Mutabakat taraması (`classified=false`) | D5 | 🟢 | ✅ |
| **#41** | Prometheus + Grafana (kuyruk derinliği) | D3 | 🟡 | ✅ |
| **#43** | Birleşik OpenAPI (gateway) | D7 | 🟢 | ✅ |
| **#44** | Idempotency-Key (yazma yolu) | D8 | 🟢 | ✅ |
| **#45** | Yedekleme / geri yükleme | D9 | 🟢 | ✅ |
| **#51** | İşletme çekilişi (commit-reveal + drand, QR kupon, iptal/erken çekiliş) | — | 🟡 | ✅ |

> **#51 notu (2026-08-23):** bu satır panoya bir süre HİÇ eklenmemişti; özellik kodda
> tamamen vardı (11 uç, worker, drand, 3 migration, 37 test) ama pano onu bilmiyordu.
> Tasarım ve dilim dökümü `cekilis.md`'de. **Para akmaz** — işletme kendi ürününü
> pazarlama amacıyla verir, bu yüzden §5'teki "sipariş/ödeme yapılmayacak" kararını
> ihlal etmez.
>
> **#41 notu (2026-09-17):** 8 FastAPI servisine `prometheus-fastapi-instrumentator` ile
> tek satırlık `/metrics` eklendi (gateway bunu dışarı **açmaz** — health/ready gibi
> internal kalır). Kuyruk derinliği için ayrı, küçük bir servis yazıldı:
> `monitoring/queue_exporter` — `shared/event_bus.py`'deki `STREAM_*` sabitlerinden stream
> listesini **otomatik** çıkarır (yeni stream = exporter'a dokunmadan panoya düşer).
> **Canlı testte gerçek bir tasarım hatası yakalandı ve düzeltildi:** ilk tasarım tek
> metrik olarak ham `XLEN` veriyordu; ama Redis Streams'te ACK'lenen kayıt kendiliğinden
> silinmez (yalnızca `MAXLEN ~10000` aşılınca budanır), bu yüzden `XLEN` yalnızca
> **yükselir/sabit kalır**, hiç **düşmez** — "1000 event bırakıldığında tepe+düşüş görülüyor"
> ölçütünü XLEN tek başına **karşılayamıyordu** (docs/olcumler.md #40(c)'deki "yalnız
> XPENDING'e bakmak yanlış" bulgusunun aynısı). Çözüm: asıl panoda tüketici grubunun
> **gerçek backlog'u** (`lag+pending`, `lk_queue_backlog`) kullanılıyor; ham `XLEN`
> (`lk_queue_depth`) ikincil/teşhis paneli olarak kaldı. **Canlı doğrulama:** `stream:star`'a
> 1000 gerçek-id'li event bırakıldı, `lk_queue_backlog` Prometheus'ta **1000 → 522 → 0**
> olarak düştü (birkaç saniyede), aynı anda `lk_queue_depth` **1007 → 2007**'ye çıkıp orada
> sabit kaldı — iki metriğin neden ayrı tutulduğunun sayısal kanıtı. Grafana dashboard'u
> (`monitoring/grafana/dashboards/lezzet-kapisi.json`) datasource + panel'leriyle **otomatik
> provizyon edilir** (elle "Add data source" tıklama YOK). `docker compose --profile
> monitoring up -d` ile açılır (varsayılan çekirdekte değil — RAM baskısı, `ai`/`chatbot`
> profilleriyle aynı desen). Gateway'e `/admin/grafana/` reverse-proxy eklendi (#54'ün
> WebView'ı için); Grafana anonim salt-okunur modda — gerçek "yalnız admin görsün" kısıtı
> #54'te mobilin JWT kontrolüyle sağlanacak, bilinçli sınır olarak yazıldı.

### Faz 5 — Yönetim (Admin) → yeni, `veri_modeli.md`'ye rol eklenmeli

> **Neden ayrı faz, Faz 4'e değil:** Faz 4 "jüri görmez ama sorar" mühendislik kanıtı;
> Faz 5 **rol bazlı, gerçek bir ekran** (admin oturum açınca farklı yere düşer) — ürün
> özelliği. #41'i (Prometheus+Grafana) tüketen taraf burada.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#52** | Admin rolü (`credentials.role` CHECK'e ekle, JWT claim, gateway yetkilendirme, mobil `GateViewModel` üçüncü dal) | 🟢 | ✅ | — |
| **#53** | Admin bildirim yayını (tüm / yalnız kullanıcı / yalnız işletme hedefli) | 🟢 | ✅ | #52 · **#13**'ün fan-out deseni |
| **#54** | Admin gözlemlenebilirlik paneli (mobil ekran, Grafana/Prometheus verisini gösterir) | 🟡 | ✅ | #52 · **#41 ✅ (karşılandı)** |
| **#55** | Dağıtık iz (OpenTelemetry + Jaeger/Tempo) | 🔴 | ✅ | #41'den **ayrı ve daha pahalı** — bkz. not |

> **#52 not:** `services/auth/migrations/20260726120000_create_auth_tables.sql`'deki
> `CHECK (role = ANY (ARRAY['user','business']))` üçüncü değeri alacak şekilde yeni migration
> ister (mevcut satır **değiştirilmez**, `ALTER TABLE ... DROP CONSTRAINT ... ADD CONSTRAINT ...`
> ile yeni migration). Admin hesabı **kayıt ekranından açılmaz** — elle/seed ile oluşturulur
> (mobil `Kayıt ol` ekranında rol seçeneği olarak GÖRÜNMEZ). Gateway: admin uçları JWT'deki
> `role=admin` claim'ini kontrol eder (business/user ayrımı zaten var olan desenin üçüncü kolu).
> Mobil: `GateViewModel.kt:47-48`'deki `if (role == "business") {...} else {...}` ikili dalı
> üçe çıkar — mevcut kalıbın doğrudan devamı, yeni bir mimari değil.
>
> **#53 not:** Yeni servis GEREKMEZ — §5'teki "Notification Service gereksiz" kararı burada da
> geçerli. `services/business/routers/businesses.py`'deki kampanya yayını zaten
> `for alici in ...: event_bus.publish(STREAM_PUSH, {"type": EVENT_PUSH_CAMPAIGN,
> "recipient_id": alici, ...})` döngüsüyle çalışıyor (satır ~795) — admin yayını aynı deseni
> auth_db.credentials'tan role'e göre filtrelenmiş bir id listesiyle tekrar kullanır. En doğal
> yeri **auth servisi**: rol sütunu ve credential listesi zaten orada, yeni DB gerekmez. Yeni
> event türü: `EVENT_PUSH_ADMIN_DUYURU`. push_worker'a yalnızca `SABLONLAR` sözlüğüne bir satır
> eklenir (worker.py:50-83) — "#13'ün iddiasının kanıtı: yeni iş türü = yeni stream değil, aynı
> stream'e yeni tür" (burada stream bile yeni değil, sadece tür).
>
> **#54 not (2026-09-17 güncellendi — kısmen bitti, 🔄):** Mobil `AdminMetricsScreen.kt`
> (WebView) yazıldı; yol boyunca üç gerçek sorun bulunup düzeltildi (ngrok interstitial'ı →
> özel User-Agent, Grafana "Home" dashboard'ı tanımsız → doğrudan dashboard URL'i, WebView
> viewport → `useWideViewPort`/`loadWithOverviewMode`). Sonuçta Grafana'nın üst chrome'u
> (nav, breadcrumb, zaman seçici) WebView'de doğru render oluyor, konsol hatası yok — ama
> panel grid'i (asıl grafikler) boş kalıyor. Backend bağımsız doğrulandı sağlıklı: Prometheus
> 10/10 target `up`, dashboard API'si 200/gerçek JSON. Sorun Grafana'nın "scenes" motorunun
> WebView'e özgü bir viewport/ResizeObserver davranışı gibi görünüyor. **Kullanıcıyla karar:**
> daha fazla debug saatler sürebilir, #41'in asıl kanıtı (Prometheus+Grafana çalışıyor)
> zaten sağlandı — kapsam dışına alındı, masaüstü tarayıcıdan demo edilebilir. Ayrıntı ve
> düzeltmelerin tam listesi `faz5.md` #54 sonuç notunda. Seçenek (b) (native Compose özet)
> hâlâ açık alternatif.
>
> **#55 not — OpenTelemetry'yi Prometheus'la karıştırma:** kullanıcı "opentelemetry" dedi ama
> Prometheus (#41, metrik) ile OpenTelemetry (dağıtık iz, trace) **farklı sorunlar çözer**. #41
> `prometheus-fastapi-instrumentator` ile **tek satır**; OTel ise **8 servisin hepsine**
> instrumentation + context propagation + bir toplayıcı (Jaeger/Tempo) ister — üç kapıdan
> Görünürlük ve Kimlik geçer (jüri "istek 5 servisten geçerken nerede yavaşladı" sorar, mühendislik
> vitrini kimliğine tam oturur) ama Oturma zayıf: 🔴 3+ gün, kritik yolu geciktirir. **Öneri: önce
> #41 + #54 bitir (admin isteğinin gerçek karşılığı bu), #55'i yalnız vakit kalırsa al.**

### Faz 6 — Ürün Zekâsı + Admin Genişletmesi → `faz6.md`

> **Neden ayrı faz:** kullanıcının "başka neler ekleyebiliriz?" isteğiyle açılan **yeni özellik
> keşfi** — Faz 0–5'in devamı değil, ondan sonra bulunan dört ek fırsat. Dördü de var olan
> repository fonksiyonu/deseninin genişlemesi; hiçbiri yeni tablo/servis/stream gerektirmedi.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#56** | Hijyen/şikâyet uyarı rozeti (tüketiciye görünür) | 🟢 | ✅ | `label_trend` (#12/#27) deseni |
| **#57** | Admin moderasyon kuyruğu (tüm işletmeler tek listede) | 🟢 | ✅ | #52 (admin rolü) |
| **#58** | Şehir/ilçe duygu haritası (admin) | 🟡 | ✅ | #52 · #57'nin admin router'ı |
| **#59** | Sesli arama (Whisper transkripsiyon) | 🟢 | ✅ | `/chatbot/transcribe` (#26 deseni) |

> **#57 en değerli bulgu:** `br.list_reports`/`br.resolve_report` repository fonksiyonları
> **zaten vardı** (#3'ten), yalnız `require_internal_token` korumalı iç uçlardan erişilebiliyordu.
> Madde, aynı fonksiyonları `require_role("admin")` ile korunan yeni bir dışa açık uca bağlamaktan
> ibaret kaldı — sıfır yeni repository kodu. Ayrıntı: `faz6.md`.

### Faz 7 — Canlı Sinyal + Bildirim + Sesli Chatbot → `faz7.md`

> **Neden ayrı faz:** Faz 6'nın devamı olarak yapılan ikinci bir özellik keşfi turu.
> Dördü de var olan repository fonksiyonu/altyapının genişlemesi; hiçbiri yeni
> tablo/servis/stream gerektirmedi.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#61** | Fiyat değişim bildirimi (yıldız/yorum verilmiş öğede ≥%10 değişim → push) | 🟢 | ✅ | `price_history` (#24), push_worker (#13) |
| **#60** | Canlı doluluk göstergesi ("şu an X kişi burada", QR-doğrulanmış) | 🟡 | ✅ | `check_ins` (#47/#49) |
| **#62** | Chatbot sesli yanıt (TTS, #59'un tersi) | 🟢 | ✅ | Whisper/OpenAI altyapısı |

### ⛔ Yapılmayacaklar

`#9` sosyal grafik · `#29` rakip kıyas paneli · sipariş/ödeme · rezervasyon · sadakat programı ·
ML sahte yorum tespiti · çok dillilik · Kafka · GraphQL · Istio · transactional outbox ·
kendi LLM'ini eğitmek. **Gerekçeler §5'te.**

### Faz 8 — Message Service: arkadaşlık + gerçek zamanlı sohbet → `faz8.md`

> **Neden ayrı faz:** ilk kez YENİ BİR MİKROSERVİS ve yeni bir veritabanı ekleniyor;
> ayrıca projenin bugüne kadar kanıtlamadığı bir şey kanıtlanıyor — **durum tutan
> (WebSocket) bir servisi yatay ölçekleme**. Mesaj önce PostgreSQL'e yazılır, Redis
> Pub/Sub yalnızca "haber ver" katmanıdır; bu yüzden sticky session gerekmez.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#63** | Arkadaşlık (istek/kabul/çıkarma + **sessiz istek filtresi**) | 🟡 | ✅ | user arama ucu |
| **#64** | Özel mesajlaşma + işletme sohbeti + `messaging_enabled` | 🟡 | ✅ | #63 |
| **#65** | Gerçek zamanlı katman (WS + ConnectionManager + Pub/Sub) | 🔴 | ✅ | #64 |
| **#66** | Bildirim + KVKK anonimleştirme | 🟢 | ✅ | push_worker (#13) |
| **#67** | Moderasyon (işletme engelleme + mesaj şikâyeti) | 🟢 | ✅ | #64 |
| **#68** | Sosyal keşif (arkadaş puanı rozeti + aktivite akışı) | 🟡 | ✅ | #63 |
| **#69** | Mobil ekranlar (Compose) | 🔴 | ✅ | #63–#68 |
| **#70** | Dağıtım (compose · Render · K8s) + çok replica ölçümü | 🟡 | ✅ | hepsi |

### Faz 9 — Admin paneli genişletmesi → `faz9.md`

> **Neden:** canlıda metrik ekranı boştu (Render'da Prometheus yok) ve admin içerik kaldırabiliyor
> ama tekrar eden ihlalciyi durduramıyordu. Kullanıcı önerilen dört özelliğin dördünü de seçti.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#71** | Denetim kaydı (`stream:audit` → audit worker) | 🟢 | ✅ | StreamConsumer |
| **#72** | Kullanıcı yönetimi + askıya alma (anında, üç katman) | 🟡 | ✅ | #71 |
| **#73** | Canlı istatistik (DB sayıları, 5 dk cache) | 🟡 | ✅ | iç admin uçları |
| **#74** | Şüpheli etkinlik uyarıları (4 kural, anlık) | 🟡 | ✅ | #72 (IP özeti) |
| **#75** | Sistem sağlığı + DLQ + mobil 4 ekran | 🟡 | ✅ | `shared/dlq.py` |

> **Ürün kararı — kullanıcılar arası engelleme YOK.** Kullanıcının kendi önerisi:
> engelleme yerine arkadaşlıktan çıkarma. Açık kapıyı (çıkarılan kişinin istek
> yağdırması) **sessiz filtre** kapatıyor: istek yazılır, alıcıya görünmez, kimse
> engellendiğini öğrenmez. Engelleme yalnız işletme tarafında (herkes yazabiliyor).

### Faz 10 — Anlık doluluk + çalışan hesapları + izometrik salon → `faz10.md`

> **Neden:** #60 yalnız aktif check-in sayıyordu (kapasite yok, çıkış yok), #20 ilgi yoğunluğuydu.
> Gitmek isteyen biri için gerçek sinyal: işletmenin kendi çalışanlarının işlediği doluluk ve kuyruk.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#76** | Çalışan hesapları (aç/sil/yetki, ilk girişte şifre değiştirme) | 🟡 | ✅ | #72 (askı bayrağı) |
| **#77** | Anlık doluluk + kuyruk + akıllı bekleme | 🟡 | ✅ | #76 |
| **#78** | İzometrik salon (kat/bölüm, manzara, düzenleyici) | 🔴 | ✅ | #77 |
| **#79** | Sakinleşince haber ver | 🟢 | ✅ | push_worker (#13) |
| **#80** | Gerçek popüler saatler | 🟢 | ✅ | #77 · #20 |
| **#81** | Keşif rozeti + "şimdi sakin"/manzara filtresi | 🟢 | ✅ | #77 · #78 |
| **#82** | Günlük rapor | 🟢 | ✅ | #77 |

### Faz 11 — Masa rezervasyonu → `faz11.md`

> **Neden:** kullanıcı isteği — işletme izin verirse uygun saatte masa ayırtmak. §5'teki
> "rezervasyon kapsam dışı" kararı kaldırıldı; **ödeme/kapora hâlâ kapsam dışı**.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#83** | Veri modeli + EXCLUDE (çift rezervasyon imkânsız) + `rezervasyon` yetkisi | 🟡 | ✅ | #78 |
| **#84** | Uygun saatler + oluşturma + kullanıcı iptali | 🟡 | ✅ | #83 |
| **#85** | İşletme: ayar, liste, onay/red/geldi/gelmedi, masa değiştir | 🟡 | ✅ | #83 · #76 |
| **#86** | Zamanlayıcı (hatırlatma, süresi dolan istek) | 🟢 | ✅ | cekilis-worker |
| **#87** | Mobil 4 ekran (Figma B) | 🔴 | ✅ | #84 · #85 |

### Faz 12 — "Nerede yesek?" grup kararı → `faz12.md`

> **Neden:** 2026-09-26 rakip boşluk analizinde kullanıcı seçti. #30 arkadaşlık olmadığı için
> bekliyordu; Faz 8 (mesajlaşma + arkadaşlık) ve Faz 11 (rezervasyon) onu mümkün kıldı.

| # | Madde | Maliyet | Durum | Bağımlılık |
|---|-------|---------|-------|------------|
| **#30** | Grup kararı: arkadaşlarla karar odası, çoklu onay, kazanana rezervasyon | 🟡 | ✅ | #63 · #84 |
| **#88** | Chef rezervasyon yapsın (LangGraph tool → Faz 11 `uygun`/`olustur`) | 🟡 | ✅ | #14 · #84 |

> **#88 notu:** kullanıcı "hafızada kalsın, şimdilik yapmayalım" dedi (2026-09-26).

> **Aynı analizde öne çıkan diğer adaylar (seçilmedi, havuzda):** uzaktan sıraya gir (Yelp Waitlist) ·
> dolu rezervasyon saatine "boşalınca haber ver" (Resy Notify) · kişi başı tahmini hesap (Zomato) ·
> Beli tarzı ikili karşılaştırmalı kişisel sıralama · müdavim rozeti (Swarm) · iki işletmeyi kıyasla ·
> yıllık seçki ödülü · son dakika fırsatı (gel-al, ödeme yok).


### Faz 13 — Chef v2/v3 + kalan maddeler (production hariç) → `chef-v2.md` §21

> **Karar (2026-10-09, kullanıcı):** production'a çıkış hariç kalan bütün işler yapılacak.
> Mimari kararlar: Chef kalıcı hafızası (Defter + sohbet geçmişi) **user_db**'de, Chef iç uçla
> erişir · #55 OpenTelemetry **`--profile tracing` arkasında Jaeger** (RAM dar; kapalıyken iz yok).

| # | Madde | Durum |
|---|-------|-------|
| **F13.1** | Tadım animasyonları (Figma 569:39/153) · AdMob test cihazı · liste kaydırma | ✅ (cihaz doğrulaması bekliyor) |
| **#38** | BERT ölçümü (F1 / precision / recall) — eşik 0.5→0.2, mikro F1 0,70→0,81 | ✅ |
| **#88** | Chef eylemleri: rezervasyon taslağı + mobil onay (interrupt gerekmedi), saat doldu, iptal, çekiliş sonucu, fırsatlar | ✅ backend · mobil ✅ |
| **F13.4** | Chef kalıcı hafıza: Defter, sohbet geçmişi, hafızayı sil, hafıza kapalı (KVKK açık rıza) | ✅ (telefonda doğrulandı) |
| **F13.5** | Chef bağlamı: akşam planı, bağlamsal açılış, Tadım'a sor, paylaş, foto, karşılaştırma, şehir/ilçe | ✅ (akşam planı + açılış telefonda doğrulandı; diğerleri cihaz testi bekliyor) |
| **#28** | İşletme Chef'i (5 ekran) + haftalık aksiyon kartı | ✅ backend · mobil ✅ (cihaz testi bekliyor) |
| **F13.7** | Chef'te grup oylaması (Faz 12'ye bağlı) | ✅ backend · mobil ✅ (cihaz testi bekliyor) |
| **#31 · #33** | Gastro-pasaport (damga defteri) · bütçe modu (Keşfet anahtarı) | ✅ (telefonda doğrulandı) |
| **#54 · #55** | #54 native özet zaten bitmişti (pano güncel değildi) · #55 OTel + Jaeger (`--profile tracing`), uçtan uca doğrulandı | ✅ |

---

## 3. Faz haritası ve bağımlılıklar

> **Sıra tesadüfi değil:** her adım kendinden sonrakini ucuzlatır.
> **Faz 0 bitmeden Faz 1 başlamaz.** *Dağıtılamayan bir projeye özellik eklemek, özellik eklemek değildir.*

```
Faz 0  #F1 → #F2 → #F3 → #F4 → #F5 → #F6        (~4–5 gün)
Faz 1  #8 → #5 → #2+#3+#4 → #1 → #12 → #18      (~7–9 gün)
Faz 2  #23 → #24 → #32 → #26 → #27 → #15 → #17
Faz 3  parite maddeleri (zaman kalırsa)
Faz 4  ölçüm ve vitrin (#38 rapor için zorunlu)
Faz 5  #52 → #53 · #41 → #54 → (#55 opsiyonel)     (admin — kullanıcı isteği, 2026-09-17)
Faz 6  #59 → #56 → #57 → #58                        (ürün zekâsı — özellik keşfi, 2026-09-17)
Faz 7  #61 → #60 → #62                              (canlı sinyal — özellik keşfi, 2026-09-18)
```

**Bağımlılık zinciri** — sırayı bozarsan iki kez iş çıkar:

```
#1  (zengin profil) ──┬─→ #11 (diyet filtresi)
                      ├─→ #16 (birleşik filtre)
                      └─→ #21 (sahiplik doğrulama, telefon alanı)
#5  (favori) ─────────→ #6  (paylaşılabilir liste)
#4  (hız sınırı) ─────→ #7  (yorumda fotoğraf, kota)
#12 (işletme paneli) ─┬─→ #27 (etiket trendi) ──→ #28 (aksiyon kartı)
                      └─→ #29 (rakip kıyası — yapılmayacak)
#21 (sahiplik) ───────→ #3 (moderasyon) ve #12 anlamlı olur
#13 (push) ───────────→ #28, #32 bildirim ayağı
```

**Kritik yolu geciktirmeyenler** (Faz 0 sürerken paralel yapılabilir, çünkü tamamı ya da büyük
kısmı mobilde): **#8 · #31 · #33**

**Sadece üç madde yapılabilecekse:** **#8** (etiket şeridi) → **#1** (zengin profil) → **#3+#4** (güven).
Sırasıyla: sahip olduğun farklılaşmayı görünür kılar · ürünü prototip hissinden çıkarır ·
jürinin soracağı ilk soruya cevap üretir.

**En ucuz beş madde (🟢, yarım gün civarı):** #8 · #4 · #22 · #26 · #31

**Mimariyi ispatlayanlar** (yeni stream/worker ekleyerek *"iş türü başına ayrı stream"* kuralının
işlediğini gösterenler): **#13** (`stream:push`) · **#18** (`stream:account_deleted`)

> ⚠️ **Düzeltme (2026-08-23):** bu satır bir süre **#20** (`stream:view`) ve **#24**
> (`stream:price_index`) stream'lerini de sayıyordu. **İkisi de kodda yok** — planlanmışlar
> ama uygulanırken ikisi de stream'siz çözülmüş: #20 toplulaştırılmış tabloyla (`business_view_stats`),
> #24 senkron yazımla. Kodda gerçekten var olan altı stream: `stream:mail` · `stream:star` ·
> `stream:price` · `stream:comment` · `stream:push` · `stream:account_deleted`
> (`shared/event_bus.py`). Jüri bu satırdaki bir stream'i kodda arayıp bulamazsa dokümanın
> tamamının güvenilirliği sarsılır; bu yüzden iddia daraltıldı.
>
> #51 çekilişi de burada **sayılmaz**: bilerek yeni stream açmadı, `STREAM_PUSH` üzerinden
> event türü olarak akıyor (`cekilis.md` §9 "Dilim B notu"). Zamanlayıcısı stream değil
> Redis ZSET (`cekilis:zamanlayici`).

---

## 4. Rakip matrisi — bizde ne yok, kimde var

| Özellik | Yelp | Google Maps | TripAdvisor | Zomato | Yemeksepeti | Foursquare | Beli | **Biz** |
|---|---|---|---|---|---|---|---|---|
| Yıldız puanı | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Menü öğesi düzeyinde puan** | ❌ | ❌ | ❌ | kısmen | kısmen | ❌ | ❌ | **✅** |
| **Fiyat/performans puanı (0–10)** | ❌ (`$` seviyesi) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | **✅** |
| **Yapılandırılmış şikâyet etiketi (sayaç)** | ❌ (LLM özeti) | ❌ (LLM özeti) | ❌ | ❌ | ❌ | ❌ | ❌ | **✅ (BERT×8)** |
| Konum / harita / yakınımdakiler | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| AI asistan / sohbet | ✅ | ✅ | kısmen | ❌ | ❌ | ❌ | ❌ | **✅** |
| Görselden yemek tanıma | kısmen | kısmen | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ (kullanıcıya kapalı → #17) |
| Telefon / web / çalışma saati / fiyat aralığı | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | kısmen | ❌ → **#1** |
| "Şu an açık" filtresi | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ → **#1** |
| Yorumda fotoğraf | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ → **#7** |
| Yorum faydalılık oyu | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ | ❌ → **#2** |
| Yorum bildirme / moderasyon | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ → **#3** |
| İşletmenin yoruma cevabı | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ → **#12** |
| İşletme istatistik paneli | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ (rota boş) → **#12** |
| Favori / kaydetme | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ → **#5** |
| Paylaşılabilir liste / koleksiyon | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ → **#6** |
| Sosyal takip / arkadaş akışı | ✅ | kısmen | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ → **#9 (yapılmayacak)** |
| Rozet / seviye | ✅ | ✅ (Local Guides) | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ → **#10** |
| Soru-Cevap | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ | ❌ | ❌ → **#19** |
| Popüler saatler / yoğunluk | ❌ | ✅ | ❌ | kısmen | ❌ | ✅ | ❌ | ❌ → **#20** |
| Doğrulanmış işletme sahipliği | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ → **#21** |
| Diyet / alerjen filtresi | ✅ | kısmen | ✅ | ✅ | kısmen | ❌ | ❌ | ❌ → **#11** |
| Push bildirim | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ → **#13** |
| Yorum özeti (LLM) | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ → **#15** |
| Hesap silme (KVKK/GDPR) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ → **#18** |

**2026'da rakipler nereye gitti** (öneriler bunu dikkate alıyor):

- **Yelp Assistant** — sohbet artık ayrı bir sekme değil, işletme sayfasının içinde: "dışarıda
  oturma alanı var mı?" sorusuna yorumlardan/fotoğraflardan cevap üretiyor. **Menu Vision**:
  kamerayı yazılı menüye tutunca yemeklerin fotoğrafı metnin üstüne biniyor (bkz. #25).
- **Google Maps "Ask Maps"** — doğal dilde karmaşık sorgu; ayrıca **"Know before you go"**:
  yorumlardan damıtılmış ipuçları (rezervasyon nasıl yapılır, gizli menü, park nerede) ve
  yüklenen fotoğraftan otomatik yorum başlığı (bkz. #15).
- **Zomato** — mekân ve paket için **ayrı iki puan**; yemek/mutfak adıyla arama.

**Okuma:** rakipler yorumu **özetlemeye** gidiyor. Bizim BERT'imiz aynı işi **sayarak** yapıyor —
özet okunur ama filtrelenemez, sayaç filtrelenebilir ve zamana yayılabilir. Farkımız burada.

### 4.1 Bizde olup rakiplerde olmayan (sunumun omurgası)

1. **Fiyat/performans ekseni (0–10)** — Yelp'te yalnızca `$`–`$$$$` var ve puanla ilişkilendirilmiyor.
   Enflasyon ortamında Türkiye kullanıcısı için en anlamlı ikinci eksen. → **#32** onu görünür kılar.
2. **Menü öğesi düzeyinde yıldız** — Google Maps yemek bazlı puan **vermiyor**. "İşletme 4.2" ile
   "bu dürüm 4.8, ama lahmacun 2.9" arasındaki fark ürün farkıdır.
3. **8 etiketli, sayısal Türkçe şikâyet taksonomisi** — fine-tune BERT. Rakiplerin LLM özeti serbest
   metin; bizimki **sayılabilir, filtrelenebilir, trend çıkarılabilir**. → **#8**, **#27**.
4. **YOLO yemek tanıma** — bugün yalnızca işletme menü eklerken kategori öneriyor, yani **kullanıcı
   hiç görmüyor**. Elde duran ama kullanılmayan tek büyük varlık. → **#17**.

---

## 5. Bilinçli olarak yapmayacaklarımız

> *"Neden yapmadınız?" sorusunun cevabı olması, yapmış olmaktan çoğu zaman daha iyi bir
> mühendislik cevabıdır.*

| Fikir | Neden hayır |
|-------|-------------|
| **#9 Sosyal grafik** (takip + akış) | Kavramsal olarak **en büyük boşluk** ama en pahalısı: yeni tablo + akış üretimi + gizlilik ayarları + **soğuk başlangıç** (takip edecek kimse yok). Bitirme takvimine sığmaz. **Raporda tasarımıyla birlikte "gelecek çalışma" olarak anlat.** Rakipte: Yelp, Beli, Foursquare'in çekirdeği. |
| **#29 Rakip kıyas paneli** | Teknik olarak ucuzdu (tek DB içinde: `businesses` + `business_stats` + `districts`) ama **gizlilik/hukuk riski**: rakip adı verilmesi işletmeler arası sürtüşme üretir. Yapılacaksa **yalnız toplu ortalama, isim yok**. Şimdilik hayır. |
| **Sipariş / ödeme** | Lezzet Kapısı **değerlendirme** platformu. Ödeme kimliği bozar, PCI-DSS derdi getirir. ⚠️ 2026-08-23'te bir kez daha sınandı: "Askıda Yemek" (hayırsever ödemeli) tasarlandı ve **terk edildi** — üçüncü tarafa para dağıtmak TCMB lisansı ister. Yerine **`#51` İşletme Çekilişi** (`cekilis.md`) geldi: işletme kendi ürününü çekilişle verir, **hiç para akmaz**, bu karar delinmez. |
| **Rezervasyon** | Aynı gerekçe; ayrıca işletme tarafında operasyonel yük. **2026-09-26 daraltıldı:** masa/koltuk *durumu* ve anlık doluluk artık kapsamda (Faz 10, kullanıcı kararı) — "gitmeden önce bil" sinyali. Hâlâ kapsam dışı: kullanıcının rezervasyon yapması, ödeme, sipariş içeriği. Masanın "rezerve" durumu yalnız çalışanın elle koyduğu etikettir; "sipariş" yalnız sayaçtır. **2026-09-26 (Faz 11) yeniden daraltıldı:** kullanıcı artık işletme izin verirse **masa rezervasyonu yapar** (`faz11.md`). Hâlâ kapsam dışı: **ödeme/kapora**, sipariş içeriği. |
| **Sadakat / kupon programı** | Ticari model gerektirir; bitirme projesinin kapsamı değil. ⚠️ Bunun bedeli var: işlem olmadan biriktirilecek bir şey yok, yani içerik üretimini teşvik eden mekanizma yok. **#2+#3+#4 en azından var olan içeriğin kalitesini koruyor.** |
| **ML tabanlı sahte yorum tespiti** | Etiketli veri yok; yanlış pozitif **gerçek kullanıcıyı mağdur eder**. Yerine **#23** (konum doğrulaması) + **#3** (bildirme). Rapora "gelecek çalışma". |
| **Çok dillilik** | İçerik Türkçe (yorumlar, BERT); yarım çeviri çevirisizden kötü. |
| **Kafka'ya geçiş** | Bu ölçekte over-engineering. Redis Streams ACK/retry/DLQ veriyor. |
| **GraphQL** | Tek istemci var; GraphQL'in çözdüğü problem burada yok. |
| **Servis mesh (Istio)** | 8 servis için karmaşıklık/kazanç oranı çok kötü. GKE Ingress yeter. |
| **Transactional outbox** | Analiz edildi, gerekmiyor (`DURUM.md` §2.1): idempotent recompute kendini onarıyor. Yerine **#42**. |
| **Kendi LLM'ini eğitmek** | BERT zaten fine-tune edildi; ikinci model zaman yakar, katkı getirmez. |
| **YOLO → Menu iç çağrısı** | Gereksiz: mobil `/food-classification/detect_category`'yi doğrudan çağırıyor, uç JWT'li. |
| **Notification Service** | Gereksiz: Mail Worker (e-posta) + Push Worker/`stream:push` (#13) zaten var. Admin bildirim yayını (**#53**) da yeni servis açmadan bu ikisini kullanır — bkz. Faz 5. |
---

## 6. Faz özeti (`ozetler/fazN-ozet.html`) — içerik şartnamesi

Her faz bittiğinde, o fazda **ne yapıldığı ve neden öyle yapıldığı** tek bir HTML sayfasında
toplanır: `ozetler/faz0-ozet.html` … `ozetler/faz4-ozet.html`. Amaç rapor ve sunum sırasında
"bu fazda ne oldu?" sorusunu **açıp göstererek** cevaplayabilmek.

**Kime yazılıyor:** projeyi bilmeyen ama teknik olan okuyucu (jüri). Kod okumadan anlaşılmalı.

**Her özet sayfasında bulunması zorunlu bölümler:**

| # | Bölüm | İçerik |
|---|-------|--------|
| 1 | **Faz kimliği** | Faz adı, tarih aralığı, kaç madde bitti / kaç madde ertelendi |
| 2 | **Madde tablosu** | Her madde: numara · ad · maliyet · sonuç (✅/⏸) · tek cümle çıktı |
| 3 | **Ne değişti** | Yeni tablo/sütun · yeni endpoint · yeni stream/worker · yeni test sayısı |
| 4 | **En az bir şema** | Veri akışı ya da mimari çizim (fazın kendi dosyasındaki "faz bitişi" maddesi hangisini istiyorsa) |
| 5 | **Ölçülen sayılar** | Süre, p95, test sayısı, F1, imaj boyutu — **fazda ne ölçüldüyse** |
| 6 | **Verilen kararlar** | Bu fazda alınan mimari kararlar + **reddedilen alternatif** ve gerekçesi |
| 7 | **Ertelenenler** | Hangi madde neden ⏸ kaldı (boş bırakılmaz; "zaman" da bir gerekçedir) |

**Biçim kuralları:**

- **Tek dosya, dışa bağımlılık yok** — CSS gömülü, görsel yoksa şema **inline SVG** ya da
  ```mermaid``` bloğu. İnternet olmadan açılmalı.
- **Türkçe.** Terimler (endpoint, stream, consumer group) Türkçeleştirilmez.
- **Açık ve koyu tema** okunur olmalı; sabit beyaz zemin varsayma.
- Sayı yoksa "iyi çalışıyor" yazılmaz — ölçülmediyse **ölçülmedi** yazılır.
- Bir önceki fazın özetiyle **aynı iskelet** kullanılır; sayfalar yan yana okunabilmeli.

**Ne zaman üretilir:** fazın son maddesi ✅ olduğunda, `hafiza-senkron` skill'inin adımlarından
biri olarak. Fazın kendi dosyasındaki **"Faz bitişi"** bölümü, o faza özel ek içerik listesini verir
(ör. Faz 0 için compose topolojisi ve imaj boyutları, Faz 4 için karışıklık matrisi).

---

## 7. Bir madde seçilince kime devredilir

| İş türü | Ajan | Skill |
|---------|------|-------|
| Backend dilimi (migration → repository → router → test) | `backend-mikroservis` | `backend-dilim` |
| Backend + mobil birlikte, uçtan uca | — | `uctan-uca-ozellik` |
| Yapay zekâ maddeleri (#14, #15, #17, #25, #26, #28, #38) | `yapay-zeka` | `ai-katmani` |
| Dağıtım, compose, k8s, CI (#F1, #F2, #F5, #F6, #39, #41) | `dagitim-devops` | `k8s-dagitim` |
| Sorgu/indeks/performans teşhisi | `veri-sql` | `sql-performans` |
| Rakip taraması, yeni fikir, önceliklendirme | `urun-rakip` | `rakip-bosluk-analizi` |
| Model başarısı ölçümü (#38) | `yapay-zeka` | `model-olcum` |
| Yük testi (#40) | — | `yuk-testi` |
| Admin rolü + bildirim yayını (#52, #53) | `backend-mikroservis` + `mobil-compose` | `backend-dilim` + `uctan-uca-ozellik` |
| Gözlemlenebilirlik + admin panosu (#41, #54, #55) | `dagitim-devops` | `k8s-dagitim` |
| İş bitince bu dosyayı güncelleme | — | `hafiza-senkron` |

---

## 8. İlgili dosyalar

- `DURUM.md` — şu an neredeyiz, tamamlananlar, mimari kararlar, açık kalan kararlar
- `faz0.md` – `faz7.md` — madde ayrıntıları (ne, neden, nasıl, bitti sayılma ölçütü)
- `backend.md` — backend mimari & teknoloji rehberi (CLAUDE.md `@` ile içe aktarır)
- `mobil.md` — Android/Compose rehberi (CLAUDE.md `@` ile içe aktarır)
- `veri_modeli.md` — PostgreSQL şeması (tablo/sütun değişince **burası da güncellenir**)
- `mimari.md` — mimari şema çizimi
- `rule.md` — çalışma kuralları (3 seçenek kuralı, iş mantığı backend'de, hafıza senkronu)
- `legacy_analiz.md` — v1 (Firebase) arkeolojisi
- `LezzetKapisiv2Backend/README.md` — çalıştırma ve mimari özeti
