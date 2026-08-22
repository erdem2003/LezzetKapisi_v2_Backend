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

### (a) Salt-okuma repository sorgusu

`services/chatbot/repository/business_repo.py` ya da `menu_repo.py`.
Chatbot `chatbot_ro` kullanıcısıyla bağlanır: **yazma sorgusu yazma** (INSERT/UPDATE/DELETE).
İki ayrı havuz var (`business_pool()`, `menu_pool()`) — **cross-DB JOIN yok**, iki sorgu at.

```python
async def en_ucuz_yakin(pool, lng: float, lat: float, radius_m: int, limit: int):
    return await pool.fetch(
        "SELECT ... FROM ... WHERE ST_DWithin(location, ST_MakePoint($1,$2)::geography, $3) ...",
        lng, lat, radius_m,   # ONCE BOYLAM
    )
```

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

### (c) Dosyanın kendi listesine ekle

`BUSINESS_TOOLS` / `FOOD_TOOLS` / `GEO_TOOLS` listesine tool'u ekle.
`tools/__init__.py` bu üç listeyi otomatik toplar (`TOOLS_LIST`, `TOOLS_BY_NAME`) — orayı elleme.

> **Bu adımı atlarsan:** kod çalışır, test geçer, model tool'u **hiç görmez**. En sık hata bu.

### (d) Test

`tests/test_chatbot_tools.py` (34 test) deseninde. Fixture `chatbot_veri` örnek veriyi kurar.
En az iki durum sına: **dolu sonuç** ve **boş sonuç** (boş dönüşün açıklama ürettiği).

**Tool sayısı disiplini:** şu an 30 tool var (14 food + 12 business + 4 geo). v1'in 49 tool'u
bilerek 30'a indirildi — liste uzadıkça model doğru seçim yapmakta zorlanır.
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

Akış: `START → rag_check → model ⇄ tools → response_generator → END` (`graph.py:347`).
Düğümler: `rag_check_node` · `call_model_node` · `should_continue_edge` · `call_tool_node` ·
`generate_response_node`. Giriş: `sor()`.

- Model `gpt-4o-mini`. Ses→metin `gpt-4o-mini-transcribe` (`POST /chatbot/transcribe`).
- Prompt değişikliğini **ölçmeden** yapma: değişiklikten önce ve sonra aynı 5 soruyu sor,
  cevapları yan yana koy. "Daha iyi oldu" ölçülmeden söylenmez.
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
- Eşik `> 0.5`; hiçbiri geçmezse **`[7]` (belirsiz)** dönülür — boş liste dönmek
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
- [ ] RAG belgesi değiştiyse `rag/build.py` çalıştırıldı mı?
- [ ] Etiket dizisi/sırası değiştiyse **beş yerin hepsi** güncellendi mi?
- [ ] Chatbot repository'sinde yazma sorgusu yok.
- [ ] Log/print satırlarında Türkçe karakter yok (Windows cp1254).
- [ ] Sır eklenmedi; `OPENAI_API_KEY` env'den okunuyor.
- [ ] Model davranışı değiştiyse `hafiza-senkron` ile `RAKIP_ANALIZI.md` güncellendi.

---

## Bu katmanda tekrar tekrar yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Tool'u yazıp `*_TOOLS` listesine eklememek | Model tool'u hiç görmez; hiçbir hata çıkmaz |
| Docstring'i kısa/belirsiz yazmak | Model yanlış tool seçer |
| RAG belgesi değiştirip `build.py` çalıştırmamak | Eski cevaplar; sebebi görünmez |
| Etiketi araya eklemek | Tüm geçmiş sayaçlar kayar |
| Boş liste dönmek (`[7]` yerine) | Mobilde etiket şeridi çizilmez |
| `cls+1`'i "düzeltmek" | Yanlış yemek kategorisi |
| Chatbot'a yazma sorgusu koymak | `chatbot_ro` yetkisiz, çalışma anında hata |
| Sayısal veri sorusunu RAG'e yazmak | Model sayıyı metinden uydurur |
| Prompt'u ölçmeden değiştirmek | "Daha iyi oldu" doğrulanamaz |
| Worker'a FastAPI sızdırmak | `shared/internal_token` kullanılır, `internal_auth` değil |
