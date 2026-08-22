# Lezzet Kapısı v2 — Mobil (Android / Jetpack Compose) Rehberi

> Bu dosya, **LezzetKapisiv2** (Android mobil uygulama) projesinin tek doğruluk kaynağıdır.
> Mobil `CLAUDE.md` bu dosyayı `@` ile içine aktarır. Mobil tarafta bir karar verilmeden önce buraya bakılır.

---

## 1. Genel Bakış

Lezzet Kapısı mobil uygulaması, kullanıcıların işletmeleri ve yemekleri **puanlaması, yorumlaması ve fiyat/performans** değerlendirmesi yaptığı bir Android uygulamasıdır. İki hesap tipi vardır: **Kullanıcı (User)** ve **İşletme (Business)**. Uygulama **Jetpack Compose** ile tasarlanır.

---

## 2. Teknoloji Yığını (v2)

- **Dil:** Kotlin
- **UI:** **Jetpack Compose** (Material 3)
- **Mimari:** **MVVM** — `Screen` (Compose UI) → `ViewModel` (state) → `Repository` (veri) → `Model` (data class)
- **Navigasyon:** Navigation-Compose (tek `NavHost`, string route)
- **Ağ:** **Retrofit 2** + Gson converter, ayrıca token yenileme için OkHttp Interceptor
- **Görsel:** Coil (`coil-compose`)
- **Harita/Konum (v2 — YENİ):** `maps-compose` (Google Maps for Compose) + `play-services-location` (FusedLocationProvider) + Maps SDK API key. İzin: `ACCESS_FINE_LOCATION`.
- **State:** `StateFlow` / `mutableStateOf` (ViewModel içinde)
- **Kimlik (v2):** **JWT** — access + refresh token, `DataStore` / `EncryptedSharedPreferences` içinde saklanır

---

## 3. v1 → v2 Değişiklikleri (KRİTİK)

| Konu | v1 (Eski) | v2 (Yeni) |
|------|-----------|-----------|
| Auth | Firebase Auth (`Firebase.auth`) | **JWT** — Auth Service'e Retrofit ile login/register, token'ı güvenli sakla |
| Veri okuma | Doğrudan Firestore (`Firebase.firestore`) | **API Gateway** üzerinden REST çağrıları (Retrofit) |
| Foto yükleme | Firebase Storage (`Firebase.storage`) | **Media Service** endpoint'ine multipart upload → GCS URL döner |
| Base URL | Hardcoded IP (`http://10.113.158.102:5759/...`) | **Tek Gateway base URL**, `BuildConfig`/env ile yönetilir |
| Token gönderimi | Firebase ID token | `Authorization: Bearer <access_token>` (OkHttp Interceptor otomatik ekler) |

> **Önemli:** v2'de mobil **hiçbir Firebase SDK'sı kullanmaz**. Tüm veri erişimi backend API Gateway üzerinden REST ile yapılır. Firestore'a doğrudan erişim (v1'deki `LoginRepository`, `RegisterRepository` gibi) tamamen kaldırılır.

---

## 4. Paket / Klasör Yapısı (v1'den korunan, MVVM)

```
com.bitirmeprojesi.lezzetkapisiv2/
├── MainActivity.kt
├── ui/theme/            # Color.kt, Type.kt, Theme.kt (Material 3)
├── Screens/             # Compose ekranları
├── ViewModels/          # Her ekran için ViewModel
├── Repository/          # Veri kaynağı (artık Retrofit tabanlı)
├── Model/               # data class'lar (API response/DTO)
├── Components/           # Yeniden kullanılabilir UI (BottomBar, TopBanner, ...)
├── MyNavHost/           # Navigation grafiği
├── network/             # (YENİ) Retrofit client, interceptor, API arayüzleri
│   ├── ApiClient.kt     # Tek Retrofit instance + OkHttp + auth interceptor
│   ├── AuthApi.kt
│   ├── BusinessApi.kt
│   ├── MenuApi.kt
│   ├── MediaApi.kt
│   ├── ChatBotApi.kt
│   └── FoodClassificationApi.kt
└── auth/                # (YENİ) TokenStore (DataStore), token refresh yönetimi
```

---

## 5. Ekranlar (v1'den taşınan liste)

| Route | Ekran | Açıklama |
|-------|-------|----------|
| `start` | StartScreen | Açılış / yönlendirme |
| `login` | LoginScreen | Giriş (JWT alır) |
| `register` | RegisterScreen | Kullanıcı/İşletme kaydı |
| `business_feed` / `user_feed` | HomeScreen | Ana akış |
| `search` | SearchScreen | İşletme/yemek arama |
| `business_page/{business_id}` | BusinessPageScreen | İşletme detay + menü |
| `menu_details_screen/{menu_id}` | MenuDetailsScreen | Yemek detay + yıldız/yorum/F-P |
| `business_menu_view` | MenuViewScreen | İşletmenin kendi menüsü |
| `business_menu_add` | BusinessMenuAddScreen | Menü ekle (YOLO kategori önerisi) |
| `business_menu_edit/{menuId}` | BusinessMenuEditScreen | Menü düzenle |
| `business_statistics` | BusinessStatisticsScreen | İşletme istatistik/grafik |
| `chatbot` | ChatBotScreen | AI asistan (metin + ses) |
| `settings` | SettingsScreen | Ayarlar/çıkış |

**Ortak bileşenler:** `BottomBar` (alt navigasyon), `TopBanner` (üst başlık).

---

## 6. Ağ Katmanı (v2)

- **Tek Retrofit instance**, base URL = **API Gateway** (örn. `https://api.lezzetkapisi.com/`).
- **OkHttp AuthInterceptor:** her isteğe `Authorization: Bearer <access_token>` ekler.
- **Authenticator / refresh:** 401 alınınca `refresh_token` ile yeni access token alınır; olmazsa login'e yönlendirir.
- **Endpoint grupları (Gateway path'leri):**
  - `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`
  - `GET /business-api/...`, `POST /business-api/send_comment`, `POST /business-api/send_star`, `POST /business-api/delete_comment`
  - `GET /menu-api/...`, `POST /menu-api/send_comment`, `POST /menu-api/send_star`, `POST /menu-api/send_price_performance`
  - `POST /media/upload` (multipart) → `{ url }`
  - `POST /chatbot/send_prompt`, `POST /chatbot/transcribe`
  - `POST /food-classification/detect_category`
  - `GET /business-api/nearby?lat=&lng=&radius=` → yakınımdaki işletmeler (mesafeli)

### 6.1 Konum / Harita Özelliği (YENİ)

**İşletme kaydı/düzenleme — adres girişi (2 katman):**
1. **İl → ilçe (cascading dropdown):**
   - Ekran açılınca iller yüklenir: `GET /geo/cities` (81 il, cache'li). İl dropdown'u aranabilir olmalı.
   - Kullanıcı **il seçince** o ilin ilçeleri istenir: `GET /geo/districts?plate=<il>` → ilçe dropdown'u dolar (bağımlı/cascading). İl değişince ilçe seçimi sıfırlanır.
   - İki `StateFlow`: `selectedCity` değişince ilçe listesi yeniden çekilir.
2. **Harita pin:** seçilen ilçenin merkezine odaklanan `maps-compose` haritası → kullanıcı pin'i tam noktaya sürükler / "konumumu kullan" → `lat/lng`.
3. **Kaydet:** `{ city(plate), district, address, latitude, longitude }` → Business Service.

**İşletme sayfası (görüntüleme):** marker'lı harita + "Yol tarifi al" (harita uygulamasına `Intent`).

**Yakınımdaki işletmeler:** `FusedLocationProvider` ile kullanıcı konumu (izin sonrası) → `GET /business-api/nearby` → mesafeye göre liste, kartlarda "2.3 km". İzin yoksa il/ilçe filtresine düşülür.

- **İzin:** `ACCESS_FINE_LOCATION` runtime izni.
- ⚠️ Harita/konum **ekran tasarımı** istendiğinde `rule.md` **3 seçenek kuralı** uygulanır.

> Retrofit response modelleri v1'deki `*_Retrofit` paketlerinden uyarlanır (SendCommentRequest/Response, StarRequest/Response, PricePerformanceRequest/Response, SendPromptRequest/Response, YoloResponse vb.).

---

## 7. Kimlik & Oturum (JWT)

- Login başarılı → `access_token` + `refresh_token` alınır → güvenli saklanır (DataStore/EncryptedSharedPreferences).
- Uygulama açılışında token varsa doğrulanır/yenilenir → doğrudan ana akışa.
- Rol (`user` / `business`) token/response'tan okunur → NavHost başlangıç rotası buna göre belirlenir (v1'de `checkUserType` Firestore'dan bakıyordu; v2'de Auth response'undan gelir).
- Çıkış → token'lar silinir → `start`/`login`.

---

## 8. Önyüz Tasarım Kuralı (ZORUNLU)

> Mobilde **herhangi bir ekranın/önyüzün tasarımı** istendiğinde, doğrudan tek tasarım yapılmaz.
> **Daima 3 farklı tasarım seçeneği** sunulur; kullanıcı birini seçer; sonra o seçenek uygulanır.
> Detaylı kural için `rule.md` dosyasına bakın. Bu kural istisnasızdır.

---

## 9. Domain / Veri Modelleri (mobil DTO)

- **User:** `user_id, email, username, city, gender, profile_photo, created_date`
- **BusinessInfo:** `business_id, business_name, city, average_star, count_comments, description, email, profile_photo, count_star, total_star, count_clicks, labels[8]`
- **MenuItem (Business_Menu):** `menu_id, business_id, food_name, food_description, food_price, food_photo_url, category_ids[], active, average_star, average_price_performance, count_command, menu_statistic[3]`
- **Comment / Star / PricePerformance** DTO'ları ilgili API request/response'larıyla eşleşir.
- `User_Or_Business` arayüzü (ortak `profile_photo`) korunur.

Tam alan listeleri için `veri_modeli.md`.

---

## 10. Yapılmayacaklar / Kurallar

- Firebase SDK **eklenmez** (auth, firestore, storage). `google-services` plugin'i kaldırılır.
- Base URL **hardcoded IP olmaz**; `BuildConfig` (`debug`/`release`) veya `local.properties` üzerinden gelir.
- İş mantığı (hesaplama, sıralama) mobilde değil **backend**'de yapılır; mobil yalnızca gösterir.
- Ekran tasarımında **3 seçenek kuralı** atlanmaz (`rule.md`).

---

## 11. İlgili Dosyalar

- Backend taraf: `[[backend]]` (`backend.md`)
- Mimari şema: `mimari.md`
- Veri modeli: `veri_modeli.md`
- Eski proje analizi: `legacy_analiz.md`
- Ana yol haritası: `RAKIP_ANALIZI.md`
- Çalışma kuralları (3 seçenek): `rule.md`
