# Lezzet Kapısı v1 — Eski Proje Analizi (Referans)

> Bu dosya, masaüstündeki **LezzetKapisi** (mobil) ve **LezzetKapisi_API** (backend) eski projelerinin
> yapısını, ne yaptıklarını ve v2'ye taşınırken nelere dikkat edileceğini özetler.
> Amaç: v2'de aynı iş mantığını korurken teknoloji/mimariyi modernleştirmek.

---

## 1. Eski Backend — `LezzetKapisi_API` (7 servis, FastAPI + Firebase)

Tüm servisler Python + FastAPI, ortak **Firebase Firestore** veritabanı, **Firebase Auth** ile kimlik doğrulama.

### 1.1 BusinessAPI (port 5759, prefix `/business-api`)
- `POST /send_comment` — işletmeye yorum ekler (`Business_comments`), `Business.count_comments++`.
- `POST /delete_comment` — yorum siler, `labels[]` sayaçlarından düşer, `count_comments--`.
- `POST /send_star` — işletmeye yıldız (0–5), kullanıcı başına tek (upsert), `calculate=False`.
- Auth: `verify_token` → `firebase_admin.auth.verify_id_token`. `uid != sender_id` ise 403.
- Atomiklik: Firestore `batch` ile.

### 1.2 MenuAPI (prefix `/menu-api`)
- `POST /send_comment` — menü (yemek) yorumu (`Menu_comments`).
- `POST /send_star` — menüye yıldız (0–5).
- `POST /send_price_performance` — menüye fiyat/performans (0–10), upsert.
- Collections: `Business_Menu`, `Menu_comments`, `Menu_stars`, `Menu_price_performance`.

### 1.3 CommentClassification (port 5758, prefix `/nlp`)
- `POST /classify_comment` — Türkçe BERT çok-etiketli sınıflandırma.
- Model: `BertMultiLabel`, `best_model.pt`, tokenizer `dbmdz/bert-base-turkish-cased`, `max_length=128`, sigmoid, eşik 0.5.
- 8 etiket: `hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz`.
- Hiçbir etiket eşiği geçemezse `[7]` (belirsiz) döner.

### 1.4 FoodClassificationAPI (root_path `/food-classification`)
- `POST /detect_category` — multipart görsel → YOLO → `conf > 0.5` sınıflar, `cls+1` olarak liste.
- Menü foto eklerken kategori otomatik önerisi için kullanılır.

### 1.5 ChatApi (prefix `/chatbot`)
- `POST /send_prompt` — LangGraph agent (gpt-4o-mini) + ~50 tool + RAG (Chroma, `text-embedding-3-small`, eşik 0.55, query expansion). Firebase Auth.
- `POST /transcribe` — ses dosyası → metin (`gpt-4o-mini-transcribe`).
- Graph düğümleri: `rag_check → (rag_response | model) → tools → response_generator`.
- Tool'lar Firestore'dan işletme/yemek/şehir/kategori sorgular, karşılaştırma yapar.

### 1.6 Business_Cronjob (5 dk'da bir)
- `classify_comments()` — `Business_comments` içinde `classified=False` olanları çeker, NLP servisine HTTP POST (`http://10.x.x.x:5758/nlp/classify_comment`), `labels` ve `Business.labels[8]` günceller.
- `calculate_avg_star()` — `Business_stars` içinde `calculate=False` yıldızları toplar, `average_star`, `count_star`, `total_star` günceller, `calculate=True` yapar.

### 1.7 Menu_Cronjob (5 dk'da bir)
- `menu_classify_comments()`, `menu_calculate_avg_star()`, `menu_calculate_avg_price_performance()`.
- `Business_Menu.menu_statistic[3]` günceller.

---

## 2. Eski Backend'in Zayıf Yönleri (v2'de düzeltilecek)

| Sorun | v2 Çözümü |
|-------|-----------|
| Ortak Firestore → gerçek mikroservis izolasyonu yok | Database-per-service (PostgreSQL) |
| Cronjob 5 dk polling → gecikme + yük | Redis event/queue (anlık, event-driven) |
| Hardcoded IP (`10.113.158.102:5758`) | K8s Service DNS + env/ConfigMap |
| Firebase Auth kilidi | JWT (taşınabilir, servisler arası imzalı) |
| Cache yok | Redis cache-aside |
| Kimlik dosyaları repoda açıkta (`firebase_connect.json`) | K8s Secret + Workload Identity |
| Cache/istatistik hesabı DB'ye gömülü | Ayrı Rating/NLP Worker |
| `.venv` klasörleri repoda | `.gitignore` + imaj build |

---

## 3. Eski Mobil — `LezzetKapisi` (Jetpack Compose, MVVM)

- Paket: `com.bitirmeprojesi.lezzetkapisi`.
- **Mimari:** MVVM — `Screens/` (Compose UI) → `ViewModels/` → `Repository/` → `Model/`.
- **Firebase:** Auth (login/register), Firestore (veri okuma), Storage (foto: `profile_photos/$uid.jpg`, `business_photos/$uid.jpg`, `defaults/`).
- **Retrofit:** özel API çağrıları için 4 client — `BusinessAPI_Retrofit`, `MenuAPI_Retrofit`, `ChatBot_Retrofit`, `Yolo_Category_Detect_Retrofit` (hepsi hardcoded IP).
- **Navigasyon:** tek `MyNavHost`, string route, her ekranda `viewModel()`.
- **Görsel:** Coil.
- **İki hesap tipi:** `User` ve `BusinessInfo`, ortak `User_Or_Business` arayüzü.
- **Ekranlar:** Start, Login, Register, Home, Search, BusinessPage, MenuDetails, MenuView, BusinessMenuAdd, BusinessMenuEdit, BusinessStatistics, ChatBot, Settings.
- **Bileşenler:** `BottomBar`, `TopBanner`.

### Eski mobil'in v2'de değişecekleri
- Firebase SDK (auth/firestore/storage) tamamen kaldırılır.
- Tüm veri erişimi **API Gateway** üzerinden Retrofit ile.
- Foto yükleme **Media Service** (GCS) üzerinden.
- JWT token yönetimi (interceptor + refresh + güvenli saklama) eklenir.
- Hardcoded IP → tek Gateway base URL (`BuildConfig`).

---

## 4. Korunacak İş Kuralları (Domain)

- Yıldız: işletme/menü 0–5; fiyat/performans 0–10; kullanıcı başına tek oy (upsert).
- Yetki: işlemi yapan kimlik ile `sender_id` eşleşmeli (403 aksi halde).
- Yorum silinince ilgili `labels`/`count` sayaçları düşürülür.
- NLP 8 etiket + belirsiz; YOLO `conf>0.5`, `cls+1`.
- Chatbot tool mantığı korunur ama veri kaynağı PostgreSQL olur.

---

## 5. İlgili Dosyalar
- `[[backend]]` · `[[mobil]]` · `mimari.md` · `veri_modeli.md` · `RAKIP_ANALIZI.md` · `rule.md`
