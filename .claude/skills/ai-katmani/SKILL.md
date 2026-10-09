---
name: ai-katmani
description: Lezzet Kapısı v2'nin yapay zekâ katmanına dokunma sırası ve kontrol listesi — chatbot'a yeni tool ekleme (salt-okuma repository → @tool → dosya listesi → test), Chroma RAG'i yeniden indeksleme, LangGraph akışını/prompt'unu değiştirme, BERT etiket ve eşiğini elden geçirme, YOLO sınıflarını güncelleme. "Chatbot'a şu tool'u ekle", "RAG'i güncelle", "prompt'u değiştir", "yeni etiket ekle", "eşiği ayarla", "YOLO sınıfı", "embedding", "Chroma", "Whisper", "transcribe" gibi her istekte MUTLAKA bu skill'i kullan. Etiket sırası, cls+1 kaydırması, chatbot'un salt okunurluğu ve tool kayıt defteri burada denetlenir.
---

# Yapay Zekâ Katmanına Dokunma

Bu katmanda hatanın belirtisi yoktur: kod çalışır, test geçer, sonuç **yanlış** olur.
Bir etiket kayması ya da kaydedilmemiş bir tool çalışma anında hiçbir uyarı vermez.
Bu yüzden sıra ve kontrol listesi burada koddan daha önemli.

---

## 0. Önce karar: bu iş hangi parçaya ait?

| İstek | Parça | Dosyalar |
|-------|-------|----------|
| "Chatbot şunu da bilsin/sorabilsin" | Yeni **tool** | `services/chatbot/tools/`, `repository/` |
| "Chatbot şu konuyu anlatabilsin" (statik bilgi) | **RAG belgesi** | `services/chatbot/rag/documents.py` + yeniden indeks |
| "Cevap üslubu/akış değişsin" | **graph/prompt** | `services/chatbot/graph.py` |
| "Yorumlar yanlış etiketleniyor" | **BERT** | `services/nlp/` (+ eşik) |
| "Yemek kategorisi yanlış" | **YOLO** | `services/yolo_food_classification/` |

Yanlış parçayı seçmek en pahalı hata: tool ile çözülebilecek şeyi RAG'e yazmak, cevabı
istatistik yerine metinden uydurtur.

**Kural:** sayısal/güncel veri sorusu → **tool**. Değişmeyen açıklama/tanım → **RAG**.

---

## 1. Yeni chatbot tool'u — dört adım, sırası bozulmaz

### (a) Salt-okuma iç uç çağrısı

Chatbot **hiçbir veritabanına bağlanmaz** (F3-F4: `chatbot_ro` rolü kaldırıldı). Veri yalnız
business/menu servislerinin iç uçlarından gelir: `services/chatbot/repository/business_repo.py`
ya da `menu_repo.py` içindeki `_get(client, yol, params)` ile. Sorgu (SQL) **o servisin kendi
repository'sine** yazılır ve `/…-api/internal/...` ucu açılır (`backend-dilim` skill'i).

`_get` sonucu **önbelleğe alır** (`repository/onbellek.py`): genel 10 dk, yakınımdaki 2 dk,
id/karşılaştırma 5 dk, kişisel (`/users/`) 60 sn; değerinde `random`/`rastgele` geçen çağrı
önbelleğe girmez. Her çağrıda farklı sonuç vermesi gereken yeni bir uç ekliyorsan bunu kontrol et.

### (b) `@tool` fonksiyonu

`tools/business_tools.py` · `food_tools.py` · `geo_tools.py` — konuya en yakın dosyaya.

```python
@tool
async def get_cheapest_nearby_foods(lat: float, lng: float, radius_km: float = 3) -> dict:
    """Kullanicinin konumuna yakin, fiyat/performansi en yuksek yemekleri dondurur.
    Kullanici "yakinimda ucuz/hesapli ne var" dediginde cagir."""
```

- **Docstring burada yorum değil, arayüzdür.** Model tool'u yalnızca bu metne bakarak seçer.
  "Ne döndürdüğü" ve **"kullanıcı ne dediğinde çağrılacağı"** ikisi de yazılır.
- `tools/common.py` yardımcılarını kullan: `yanit()` · `bos()` · `satirlar()` · `limitle()` ·
  `etiketleri_adlandir()` · `LABEL_NAMES`. Kendi dönüş formatını uydurma.
- Şehir **adı** parametre alınır, plakaya tool içinde çevrilir (`_plaka` deseni) — modele
  "Ankara'nın plakası 06" bilgisini yükleme.
- Sonuç boşsa hata değil, **açıklama** dön (`bos(...)`).

### (c) Dosyanın kendi listesine ekle — VE niyet yönlendiricisine

1. `BUSINESS_TOOLS` / `FOOD_TOOLS` / `GEO_TOOLS` / `KISISEL_TOOLS` listesine ekle.
   `tools/__init__.py` bunları otomatik toplar (`TOOLS_LIST`, `TOOLS_BY_NAME`) — orayı elleme.
2. **`services/chatbot/yonlendirici.py` → `NIYETLER`** içinde ilgili niyetin araç kümesine ekle
   (gerekirse niyetin desenini genişlet). Yönlendirici soruya göre modele 33 yerine 6–21 araç
   bağlar; bir niyet tanınıp araç hiçbir kümede yoksa model onu **o soruda görmez**.

> **Bu adımlardan birini atlarsan:** kod çalışır, test geçer, model tool'u görmez. En sık hata bu.
> `tests/test_chef_hiz.py::test_yonlendirici_kumelerindeki_tum_adlar_gercek_arac` yalnız ters
> yönü (kümede olmayan ad) yakalar; "araç hiçbir kümede yok"u yakalamaz — elle kontrol et.

### (d) Test

`tests/test_chatbot_tools.py` (34 test) deseninde. Fixture `chatbot_veri` örnek veriyi kurar.
En az iki durum sına: **dolu sonuç** ve **boş sonuç** (boş dönüşün açıklama ürettiği).

**Tool sayısı disiplini:** şu an 33 tool var (14 food + 12 business + 4 geo + 3 kişisel). v1'in
49 tool'u bilerek azaltıldı — liste uzadıkça model doğru seçim yapmakta zorlanır.
Yeni tool açmadan önce **mevcut birine parametre eklenebilir mi** diye bak.

---

## 2. RAG belgesi değiştirme

1. `services/chatbot/rag/documents.py` içinde belgeyi güncelle/ekle.
2. **`services/chatbot/rag/build.py` çalıştır** — yoksa Chroma eski içerikle cevap vermeye
   devam eder ve bunun hiçbir belirtisi olmaz.
3. Eşik **0.55**; benzerlik bunun altındaysa RAG devreye girmez, model tool'lara döner.
   Eşiği değiştireceksen önce birkaç örnek soruyla ölç, sonra değiştir.
4. `chroma/` dizini diskte durur; K8s'te kalıcı birim mi imaja gömülü mü olacağını
   `dagitim-devops` ajanına söyle.

---

## 3. LangGraph akışı / prompt

Akış: `START → rag_check → model ⇄ tools → END` (2026-10-09'dan beri; response_generator
kaldırıldı — modelin son turu cevabı yazar ve akar). Düğümler: `rag_check_node` ·
`call_model_node` · `should_continue_edge` · `call_tool_node`. Giriş: `sor()` / `sor_akis()`.

- **Sistem mesajı iki parça:** `_SABIT_SISTEM` (her istekte birebir aynı → OpenAI önek
  önbelleği) + `_baglam_mesaji` (konum, RAG notları). Değişken bir şeyi sabit talimata
  **ekleme**; önbellek düşer, süre ve maliyet artar.
- Akış ilk olay olarak `durum {asama: "dusunuyor"}` gönderir; mobil bunu adım listesinde gösterir.

- Model `gpt-4o-mini`. Ses→metin `gpt-4o-mini-transcribe` (`POST /chatbot/transcribe`).
- Prompt, docstring, yönlendirici ya da graph değişikliğini **ölçmeden** yapma. Ölçüm aracı:
  `python -m scripts.chef_olcum --kota-sifirla` (chatbot `CHATBOT_OLCUM=1` ile açık olmalı;
  30 soruluk altın set `tests/olcum/altin_set.json`, sonuç `tests/olcum/<tarih>-<etiket>.json`).
  Eşik: araç isabeti ≥ %90, veri kontrolü hatası 0; süre hedefleri `hafiza/chef-v2.md` §15.
  Windows'ta `localhost` yerine `127.0.0.1` kullan (localhost istemciye ~3 sn ekliyordu).
- Karşılaştırmayı **aynı saatte** yap: OpenAI gecikmesi saatten saate değişir; eski kodu ayrı
  bir git çalışma kopyasında başka portta açıp arka arkaya ölç.
- Yeni düğüm eklemek graph'ı karmaşıklaştırır; önce mevcut düğümün içinde çözülüp
  çözülemeyeceğine bak.
- **Maliyet gerçek:** her istek para harcıyor; gateway `/chatbot/` için bilerek `burst=5`.
  Döngü içinde LLM çağırma.

---

## 4. BERT (yorum sınıflandırma)

**Etiket sırası bir veri sözleşmesidir:**

```
0 hijyen · 1 kurye · 2 kotu_lezzet · 3 porsiyon · 4 eksik_urun
5 fiyat_problemi · 6 genel_olumlu · 7 belirsiz
```

Karşılığı olan yerler: `services/nlp/labels.py` · `business_stats.labels[8]` ·
`menu_stats.menu_statistic[3]` · mobil `LabelInfo` haritası · chatbot `LABEL_NAMES`.

- **Yeni etiket araya eklenmez, sona eklenir.** Araya eklersen geçmiş tüm sayaçlar kayar ve
  bunu fark etmenin yolu yoktur.
- Dizi boyu (`[8]`) değişiyorsa migration + repository + mobil + chatbot **hepsi** güncellenir.
- Eşik `> 0.2` (#38 ölçümüyle 0.5'ten indirildi, `tests/olcum/bert_olcum.json`); hiçbiri geçmezse **`[7]` (belirsiz)** dönülür — boş liste dönmek
  mobilde oran şeridini hiç çizdirmez.
- Metin `preprocess.clean_text` ile temizlenir, `max_length=128`.
- Eşiği değiştireceksen **`model-olcum` skill'ini çağır**: eşik F1'e göre seçilir, hisle değil.
- NLP servisi gateway'de yok; tek uç internal `POST /internal/classify`. **Dışarı açma.**

---

## 5. YOLO (yemek tanıma)

- `conf > 0.5`, dönüş **`cls + 1`**. Bu kaydırma `menu_db.food_categories.food_id` seed'iyle
  hizalı — "hata" sanıp düzeltme, kategoriler bir kayar.
- Sınıf listesi `services/yolo_food_classification/CLASSES.md`. Sınıf eklenirse
  `food_categories` seed'i de genişletilmeli (bu kısım `backend-dilim` skill'inin işi).
- Model dosyası `best.pt`; taşıma/yeniden adlandırma Dockerfile yolunu kırar.

---

## 6. Bitirme kontrolü

- [ ] `python -m pytest` **yeşil** (sayıyı söyle). Chatbot tarafı:
      `tests/test_chatbot_tools.py` + `tests/test_chatbot_api.py`.
- [ ] Yeni tool ilgili dosyanın `*_TOOLS` listesinde mi? (`TOOLS_LIST` uzunluğunu doğrula)
- [ ] Yeni tool `yonlendirici.py` → `NIYETLER` içinde bir kümede mi?
- [ ] Davranış değiştiyse `scripts/chef_olcum.py` koşuldu, isabet ≥ %90 ve veri hatası 0 mı?
- [ ] RAG belgesi değiştiyse `rag/build.py` çalıştırıldı mı?
- [ ] Etiket dizisi/sırası değiştiyse **beş yerin hepsi** güncellendi mi?
- [ ] Chatbot repository'sinde yalnız GET iç uç çağrısı var (SQL yok, yazma yok).
- [ ] Log/print satırlarında Türkçe karakter yok (Windows cp1254).
- [ ] Sır eklenmedi; `OPENAI_API_KEY` env'den okunuyor.
- [ ] Model davranışı değiştiyse `hafiza-senkron` ile `RAKIP_ANALIZI.md` güncellendi.

---

## Bu katmanda tekrar tekrar yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Tool'u yazıp `*_TOOLS` listesine eklememek | Model tool'u hiç görmez; hiçbir hata çıkmaz |
| Tool'u yönlendirici kümesine eklememek | Niyet tanınan sorularda model tool'u görmez |
| Değişken bağlamı sabit sistem mesajına gömmek | Önek önbelleği düşer; süre ve maliyet artar |
| "localhost" ile ölçmek (Windows) | Her isteğe ~3 sn sahte gecikme |
| Docstring'i kısa/belirsiz yazmak | Model yanlış tool seçer |
| RAG belgesi değiştirip `build.py` çalıştırmamak | Eski cevaplar; sebebi görünmez |
| Etiketi araya eklemek | Tüm geçmiş sayaçlar kayar |
| Boş liste dönmek (`[7]` yerine) | Mobilde etiket şeridi çizilmez |
| `cls+1`'i "düzeltmek" | Yanlış yemek kategorisi |
| Chatbot'a SQL/yazma koymak | Mikroservis sınırı ihlali; chatbot'un DB bağlantısı yok |
| Sayısal veri sorusunu RAG'e yazmak | Model sayıyı metinden uydurur |
| Prompt'u ölçmeden değiştirmek | "Daha iyi oldu" doğrulanamaz |
| Worker'a FastAPI sızdırmak | `shared/internal_token` kullanılır, `internal_auth` değil |
