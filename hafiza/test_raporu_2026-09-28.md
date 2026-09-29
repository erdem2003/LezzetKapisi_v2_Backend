# Uçtan uca test turu — 2026-09-28

Ortam: yerel yığın (docker compose, AI dahil) + ngrok tüneli. Cihazlar: Xiaomi Redmi 10X (Android 11),
emülatör Pixel_7 (API 36, 1080×2400) ve Pixel_2 (1080×1920). Hesaplar: `telefontest` (kullanıcı, telefon),
`emutest` (kullanıcı, emülatör), `demo.kordon` (işletme), `garson.test` (çalışan), `admin.test` (admin).

Önem: **Y** yüksek · **O** orta · **D** düşük/görsel/metin.

## 1. Hatalar (davranış yanlış)

| # | Önem | Ekran | Bulgu | Kanıt / yer |
|---|---|---|---|---|
| 1 | Y | İşletme paneli, İstatistik | "Bugün · son 24 saat" kartı tüm zamanların sayılarını gösteriyor; 7/30/90 gün çipleri özeti değiştirmiyor. Son yorum 10 gün önce iken "15 yeni yorum". | `business_statistics` özet alanları `stats_for` (tüm zamanlar); `days` yalnız `timeseries`e uygulanıyor |
| 2 | Y | Menüm | "Pasif yap" sonrası ürün listeden kayboluyor, geri aktif edilemiyor. Sayaç "4 ürün · 0 pasif" (doğrusu 5 · 1 pasif). | Menüm herkese açık `GET /menu?business_id=` kullanıyor; `menu_repo.py:111 AND active` |
| 3 | Y | Sohbet, Sohbetler, işletme sayfası yorumları | Saatler UTC (yerel 21:06 → "18:06", yorum 22:21 → "19:21"). Menü detayı ise yerele çeviriyor. | Tüm cihazlarda |
| 4 | O | Bildirim yönlendirme | Hedef ekran zaten açıkken bildirime dokununca aynı ekranın ikinci kopyası açılıyor (Sohbet, Rezervasyonlarım). | NavGraph bildirim `navigate` → `launchSingleTop` yok |
| 5 | O | Bildirim → Çekiliş | "Kazandın!" (`push.cekilis_kazandin`) dokununca hedef yok; uygulama son ekranda açılıyor. | `BildirimHedefi.intenttenCoz`'da çekiliş türleri yok |
| 6 | O | İşletme sayfası | Üstteki "Menüden bul" eylem kutusu işlevsiz. | `BusinessPageScreen.kt:260` `onMenudenBul = { }` |
| 7 | O | Chef (chatbot) | Konum izni verildiği halde istek yalnız `{"prompt"}`; bot "konum izni ver" diyor. | `ChatBotScreen` yalnız `getCurrentLocation`, `lastLocation` yedeği yok |
| 8 | O | İşletme profili düzenle | Üst çubuk durum çubuğunun altında; üstteki "Kaydet"e dokunuş hiç istek üretmiyor (alttaki çalışıyor). | `statusBarsPadding` yok (kullanıcı düzenleme ekranında düzeltildi) |
| 9 | O | Diyet / alerjen filtresi | "Fındık içeriyor", "Deniz ürünü" içerenleri listeliyor; alerjisi olan hariç tutmayı bekler. | Dahil etme mantığı |
| 10 | O | Doluluk (işletme + kullanıcı) | "2 / 51 kişi" iken "%0"; Sayaç'taki "Bugün → Giriş" 0/— kalıyor (Rapor 2 gösteriyor). | Yüzde yuvarlama + özet yenilenmiyor |
| 11 | O | Admin / Moderasyon | "Onayla" 204 dönüyor ama liste yenilenmiyor; işletme adı yerine UUID. | `POST /admin/reports/{id}/resolve` |
| 12 | O | Sohbet (mesajlaşma kapatma/açma) | İşletme mesajlaşmayı kapatınca/açınca kullanıcının açık sohbetine canlı yansımıyor; gönderme denemesinde mesaj sessizce kayboluyor. | WS olayı yok |
| 13 | O | Nerede yesek? / Öner | Varsayılan "Şimdi sakin" filtresi bayat doluluklu işletmeyi eliyor; sonuç boşken geri bildirim yok. | `/nearby?...&sakin=true` → `[]` |
| 14 | D | İstatistik | Dönüşüm %125 (yorum > görüntülenme); "En çok konuşulan"da 0 yorumlu ürün. | |
| 15 | D | İşletme paneli | "Son Yorumlar → Tümü" İstatistikler'i açıyor. | |
| 16 | D | Yorum kartları | Yazar "Kullanıcı": her yorum için ayrı `GET /users/{id}` (N+1), profilsiz yazarda 404. | |
| 17 | D | Bildirim → Arkadaşlar / Rezervasyon | İstek bildirimi Arkadaşlar'ı "Arkadaşlar · 0" sekmesinde; rezervasyon bildirimi paneli "Sayaç" sekmesinde açıyor. | |
| 18 | D | İşletme sayfası / Ziyaret | "Buradayım" (check-in 200) sonrası "Ziyaretini doğrula" kartı değişmiyor. | |
| 19 | D | Rezervasyon (işletme) | Yanıtlanmadan kapanan rezervasyon listede "yanıtlanmadı", detayda "kapandı". | |
| 20 | D | YOLO | Baklava → "hamburger", Adana kebap → "balik/manti". | Model doğruluğu |
| 21 | D | NLP (BERT) | "Garson cok kaba… yemekler soguk" → yalnız "belirsiz". | Eşik 0.5, Türkçe karaktersiz metin |
| 22 | D | Nerede yesek? | Manuel adayda mesafe kontrolü yok (İzmir grubuna Bursa işletmesi). | |

## 2. Metin / görsel / tutarlılık

- Kullanıcıya teknik not: İstatistik'te "Bu bölüm menü servisinden ayrı çağrılır…", işletme sayfasında "⚠️ Bu, sayfa ilgisinin yoğunluğudur…", kartlarda "eski veri", aday kartında "doluluk paylaşılmıyor" (aslında bayat).
- Gün şeridinde bugün "Bug" (Rezervasyon yap, Nerede yesek?).
- "Konak'da" (doğrusu "Konak'ta"): ek sabit.
- YOLO/kategori etiketleri slug ("hamburger", "patates kizartmasi", "balik").
- Tarih/saat biçimi dağınık: "2026-09-18", "2026-09-18 21:07", "18 Eyl 2026 21:07"; "0sa 5dk"; "Katılım 2026-09-28 tarihinde kapanıyor" (saat yok).
- Para biçimi: "65 ₺" / "₺65".
- Kupon kartı: "2 × Patates Kızartması" (kazanan 1 adet aldı), son kullanma ve kullanım talimatı yok.
- Geri düğmesi: Koleksiyonlarım'da sağda; Doluluk panelinde hiç yok; Masa QR'da "Menü" etiketi.
- Telefonda (büyük yazı): "Yakınımdaki" çipi kesik, Sohbetler başlığında Arkadaşlar düğmesi taşıyor, "1 gün" çipi kırılıyor; yatay modda alt menü içeriği kaplıyor.
- Boş durumlar: Kampanyalarım'da oluşturma düğmesi yok; yorum bildirince onay yok ve düğme değişmiyor.
- İşletme Chef'inde müşteri odaklı öneriler.
- Admin duyuru: tüm kullanıcılara gönderimde onay yok.
- Doğrulamadan sonra otomatik giriş yok, e-posta ön-dolmuyor; 81 il listesinde arama yok.

## 3. Çalışanlar (olumlu)

Kayıt → kod → giriş → profil (şehir dahil) · mesajlaşma (kullanıcı↔kullanıcı, kullanıcı↔işletme, ~3 sn WS) ·
mesaj/arkadaşlık/rezervasyon/çekiliş/karar/duyuru push'ları · rezervasyon istek→onay→iptal · çekiliş katılım,
otomatik çekim, adalet doğrulaması · Nerede yesek? uçtan uca · menü ekle/düzenle · salon masa ekle/şekil/sil/durum ·
çalışan hesabı + ilk girişte şifre + yetkiler · işletme engelleme · admin askıya alma/kaldırma, uyarılar, sistem, duygu haritası ·
kampanya · koleksiyon · soru-cevap · yorum bildir · diyet filtresi (pasif ürünü dışlıyor) · harita.

## 4. Test edilemeyenler

Yeni işletme kaydının profil sihirbazı (harita adımı), Hesabımı sil, sesle arama/sesli yorum, QR okutma (kamera),
menü OCR sonucu, işletmenin yoruma/soruya cevabı, favoriler/koleksiyona ekleme listesi, Gözlemlenebilirlik paneli.
Sebep: bellek kritik seviyeye düşünce ngrok tüneli ve emülatörler durduruldu.

## 5. Düzeltmeler (2026-09-29)

Tablo 1'deki önemli hatalar (#1–#12) düzeltildi. Backend testleri: `tests/test_test_turu_duzeltmeleri.py` (6 test), tam paket 492/493
(tek kırmızı `test_salon_masalar`: İstanbul 00:00–00:50 arasında gün sıfırlaması yüzünden zamana bağlı, değişiklikten bağımsız).

| # | Çözüm |
|---|---|
| 1 | `/statistics` yanıtına `window_star_count / window_average_star / window_comment_count` (seçilen `days`). Panel "Bugün" kartı ve istatistik özeti bunları gösterir; görüntülenme "toplam" (zaman damgası yok). Dönüşüm %100 ile sınırlı. |
| 2 | `GET /menu-api/menu/mine` (yalnız işletme, pasifler dahil, cache'siz); "Menüm" bunu kullanır. |
| 3 | Mobil `ui/component/Zaman.kt`: ISO → cihaz saat dilimi. Sohbet, sohbet listesi, işletme/menü yorumları, panel, kampanya, çekilişlerim, kuponlarım. |
| 4 | Bildirim yönlendirmesi: hedef zaten üstteyse yeniden açılmaz (id karşılaştırma / launchSingleTop). Çekiliş ve kampanya bildirimleri eşlendi. |
| 5 | "Menüden bul" eylem kutusu OCR ekranına bağlandı. |
| 6 | Chatbot: `getCurrentLocation` null/başarısızsa `lastLocation`; COARSE izin de kabul. |
| 7 | İşletme profili düzenle: `statusBarsPadding`. |
| 8 | `/menu/by-diet?exclude=` — alerjen etiketleri dışlanır; mobil çipler "Fındık içermeyen / Deniz ürünü içermeyen". |
| 9 | Doluluk oranı `max(sayaç, dolu koltuk) / koltuk` (gösterilen kişiyle aynı kaynak); alan oranı yalnız masalar. Sayaç'ın "Bugün" özeti olaydan sonra tazelenir. |
| 10 | Kök neden: `ApiHelper` 204'ü (gövdesiz) hata sayıyor, iyimser güncelleme geri alınıyordu → 204 başarı. Kuyrukta `business_name`. |
| 11 | Business `PATCH messaging_enabled` değişince message servisinin iç ucu (`POST /message-api/internal/businesses/{id}/messaging`) açık sohbetlere `business_messaging` WS olayı yayar; sohbet ekranı girişi anında kilitler/açar. |

**Telefonda doğrulandı (2026-09-29, Redmi 10X):** 11 maddenin tamamı. Saatler yerel (21:39, önce 18:39);
bildirim açık ekranı çoğaltmıyor, "Kazandın!" → Kuponlarım; Menüden bul → OCR; chatbot isteğinde lat/lng;
"Fındık içermeyen" → `exclude=findik_iceriyor`; mesajlaşma kapat/aç açık sohbete ~4 sn'de yansıyor; "Bugün" kartı
1 oy · 1 yorum, 7/90 gün özeti değişiyor; Menüm "1 pasif", Aktif yap/Pasif yap; üst "Kaydet" PATCH 200;
+2 → "2/51 · %4" ve Bugün Giriş 2; moderasyon "İşletme: Adana Sofrası", Onayla → "0 bekleyen".
Test sırasında bulunan ek düzeltme: doluluk yüzdesi kırpılıyordu (%3,9 → "%3"), artık yuvarlanıyor.
