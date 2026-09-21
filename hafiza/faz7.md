# Faz 7 — Canlı Sinyal + Bildirim + Sesli Chatbot

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz6.md`
>
> Faz 6 ve ardından bir güvenlik denetiminden (`DURUM.md` §3.2) sonra kullanıcı yine
> "başka ne ekleyebiliriz?" diye sordu. Bir `Explore` ajanıyla dört aday önerisinin
> hiçbirinin zaten yapılmadığı doğrulandı; kullanıcı üçünü seçti: **Canlı doluluk
> göstergesi, Fiyat değişim bildirimi, Chatbot sesli yanıt (TTS)**. "Yorum fotoğrafı
> otomatik etiketleme" seçilmedi.
>
> **Devir:** `backend-mikroservis` + mobil, tek oturumda uçtan uca (backend + mobil).
> **Durum:** **3/3 ✅**
> **Son güncelleme:** 2026-09-18

---

## Fazın maddeleri

| Sıra | # | Madde | Maliyet | Durum | Bağımlılık |
|------|---|-------|---------|-------|------------|
| 1 | **#61** | Fiyat değişim bildirimi | 🟢 | ✅ | `price_history` (#24), push_worker (#13) |
| 2 | **#60** | Canlı doluluk göstergesi | 🟡 | ✅ | `check_ins` (#47/#49) |
| 3 | **#62** | Chatbot sesli yanıt (TTS) | 🟢 | ✅ | Whisper/OpenAI altyapısı (#59) |

---

## #61 — Fiyat değişim bildirimi 🟢 ✅

**Ne:** Bir menü öğesine daha önce yıldız/yorum bırakmış kullanıcılar, o öğenin fiyatı
≥%10 değişince push bildirimi alır.

**Backend:** `menu_repo.ilgilenen_kullanicilar(db, menu_id)` (yeni — `menu_stars UNION
menu_comments`, kendiliğinden tekilleşir) · `EVENT_PUSH_PRICE_CHANGE` (`shared/event_bus.py`)
· `update_menu_item` router'ı (`services/menu/routers/menu.py`) fiyat eşiği aşınca
bağlamlı `title`/`body` ile (`"İskender Kebap fiyatı %19 düştü."`) her ilgilenen
kullanıcıya `STREAM_PUSH` yayınlıyor — worker'ın kendi SABLONLAR yedeği de eklendi
(`workers/push_worker/worker.py`), ama publisher zaten dinamik metni gönderdiği için
yedek yalnızca title/body eksik gelirse devreye girer.

**Sonuç (2026-09-18).** Uçtan uca gerçek veriyle doğrulandı: bir kullanıcı gerçek bir
menü öğesine (İskender Kebap) yıldız verdi, fiyat 320→260 (%19) değiştirildi → push_worker
doğru alıcıyı buldu ("Cihaz kaydi yok" — cihaz jetonu yoktu, beklenen davranış). Sahte
bir cihaz jetonu kaydedilip tekrar edildi: `Bildirim gonderildi: tur=push.price_change
alici=... cihaz=1` — tam gönderim denemesi doğrulandı (FCM'in kendisi sahte jetonu
reddetti, beklenen). `pytest -k "menu or push"` yeşil.

---

## #60 — Canlı doluluk göstergesi 🟡 ✅

**Ne:** İşletme detay sayfasında "Şu an X kişi burada" — QR check-in ile doğrulanmış
gerçek zamanlı sinyal (rakiplerin tahmini "popular times"ından farklı).

**Backend:** `businesses_repo.aktif_checkin_sayisi(db, business_id)` (yeni —
`WHERE expires_at > now()`, var olan `count_check_ins`in "aktif" varyantı, yeni tablo
yok) · `BusinessOut.aktif_checkin` (yalnız detay ucunda dolar, #56 ile aynı best-effort
desen) · `GET /businesses/{id}` router'ına eklendi.

**Mobil:** `BusinessPageScreen.kt`'ye yeni bir rozet (1.4 numaralı bölüm, hijyen
rozetinin hemen altında) — `OlumluRenk` (yeşil) + `Icons.Outlined.Groups`, yalnız
`aktifCheckin > 0` iken görünür.

**Sonuç (2026-09-18).** Gerçek bir check-in satırı elle eklenip (`expires_at` gelecekte)
detay ucu `aktif_checkin: 1` döndüğü doğrulandı; satır silinince `0`'a döndüğü doğrulandı.
Emülatörde canlı: Adana Sofrası sayfasında **"Şu an 1 kişi burada"** rozeti doğru
görünüyor. `BUILD SUCCESSFUL`, 0 hata.

---

## #62 — Chatbot sesli yanıt (TTS) 🟢 ✅

**Ne:** Chatbot'un metin cevabını sese çevirip mobilde çalınabilir hale getirme — #59
(sesli arama, STT) ile simetrik tamamlayıcı.

**Backend:** `POST /chatbot/speak` (`services/chatbot/routers/chatbot.py`) — OpenAI
`audio.speech.create` (`gpt-4o-mini-tts`), ses baytları `StreamingResponse` ile
doğrudan akıtılır (STT'deki "ses hiçbir yerde saklanmaz" ilkesiyle simetrik — GCS'e
yazılmaz). `SpeakRequest` (`PromptRequest` ile aynı 2000 karakter üst sınırı — maliyet
sınırı). `TTS_LIMITI = rate_limit("tts", limit=30, window_s=3600)` (`SES_LIMITI` ile
aynı desen, #4 kuralı).

**Mobil:** `ChatBotApi.speak` (`@Streaming`, `ResponseBody`) · `ChatBotRepository.speak`
(bayt dizisi döner) · `ChatBotViewModel.sesliDinle(index)` (bayt dizisini önbellek
dizinine geçici bir `.mp3` olarak yazar, `MediaPlayer` ile çalar; aynı balona ikinci
basış durdurur) · `ChatBotScreen.kt` — asistan balonunun altında küçük bir ikon
(`VolumeUp` → yükleniyorsa `CircularProgressIndicator` → çalarken `Stop`).

**Sonuç (2026-09-18).** Gerçek bir OpenAI TTS çağrısıyla doğrulandı: `curl` ile
`/chatbot/speak`'e gerçek metin gönderildi, gerçek bir MP3 dosyası döndü (`MPEG ADTS,
layer III, 128 kbps, 24 kHz`, 42 KB). Emülatörde canlı: Chef sekmesinde gerçek bir
soru soruldu, cevabın altındaki sesli-dinle ikonuna basıldı, backend log'unda
`POST /chatbot/speak -> 200` (gerçek `api.openai.com/v1/audio/speech` çağrısı) görüldü,
ikon doğru şekilde "Stop" durumuna geçip oynatımın sürdüğünü gösterdi. İlk denemede bir
kez geçici bir SSL/ağ hatası (`CERTIFICATE_VERIFY_FAILED`) alındı — tekrar denemede
sorunsuz çalıştı, ortamın kendi ağ dalgalanmasıydı (kod bugu değil). `pytest -k
chatbot` yeşil, `BUILD SUCCESSFUL` 0 hata.

---

## Ortak notlar

- Hiçbiri yeni servis/migration gerektirmedi; üçü de var olan tabloların (`price_history`,
  `check_ins`) yeni bir sorgu şekli ya da var olan altyapının (push_worker, OpenAI) yeni
  bir uç noktası.
- #61'in eşiği (%10) ve #62'nin rate limiti (30/saat) plan aşamasında mimari olarak
  sabitlenmişti; sayılar gerçek veri görülmeden değiştirilmedi.
- Aynı oturumda `gradle.properties`'e `org.gradle.java.home` sabitlendi (Gradle 8.11.1,
  JDK 25'i desteklemiyor — kullanıcı Android Studio'da bu hatayı yaşadı, CLI derlemesi
  zaten uyumlu JDK 23'ü kullanıyordu). Proje kodu değil, ortam ayarı.
