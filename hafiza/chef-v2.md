# Chef v2 — K2 sohbet tasarımı + yeni LangGraph yetenekleri

> Durum: **kararlar kesinleşti (§15, 2026-10-09), kodlanmadı.** Ekranlar onaylanınca
> `uctan-uca-ozellik` + `ai-katmani` akışıyla fazlara bölünür.
> Prototip: `C:\Users\user\Desktop\lezzet-konsept\k2-chef\index.html` (49 sahne,
> görüntüler `goruntuler\`). Figma: Lk_V2 page5, pano **584:262** (14 ekran, ana akış) ve **598:262** (28 ekran: işletme Chef'i, izinler, hata/kenar durumlar, geçmiş, sistem durumları, yanıt tipleri ve girişler). Görsel dil:
> K2 "Tadım'la Konuş" (pano 569:2). 2026-10-08: kullanıcı yalnız Chef tasarımını beğendi;
> page5'teki diğer keşif panoları silindi.

## 1. Neden

Bugünkü Chef doğru veriyi buluyor (37 salt-okuma aracı) ama:
- her sohbet sıfırdan başlıyor (hafıza yok),
- bulduğu şeyle **bir şey yaptıramıyor** (rezervasyon, grup kararı, çekiliş ayrı ekranlarda),
- neden önerdiğini anlatmıyor,
- fırsatları ve fotoğrafı bilmiyor.

## 2. Yeni yetenekler ve ekran karşılıkları

| # | Yetenek | Sahne | Graf değişikliği |
|---|---|---|---|
| 1 | **Sohbetten eylem (onaylı)** — masa ayır, grup oylaması başlat, çekilişe katıl | 07 taslak · 08 onay · 09 grup | yeni `eylem_taslagi` düğümü + **interrupt** |
| 2 | **Hafıza** — sohbet geçmişi + "Tadım'ın bildikleri" | 02 karşılama · 12 Defter | **checkpointer** + `hafiza_oku/yaz` |
| 3 | **Fırsat ve açıklama** — yakındaki kampanya/çekiliş, "neden önerdim" | 05 neden · 06 fırsatlar | 2 yeni salt-okuma tool + `gerekce` alanı |
| 4 | **Fotoğrafla sor + akşam planı** | 10 foto · 11 plan | görüntü girişi (YOLO) + `plan_evening` tool |

## 3. Mimari sınır (değişmez)

- **Chatbot salt okunur kalır.** Eylem kartı yalnız bir **öneri (taslak)**dır; onaylanınca
  işlemi **mobil uygulama** ilgili servisin mevcut ucuyla yapar (business-service
  rezervasyon / grup kararı / çekiliş uçları). Chatbot başka servisin DB'sine yazmaz,
  kullanıcı adına çağrı yapmaz → JWT ve yetki modeli değişmez.
- Hafıza chatbot servisinin **kendi** deposunda tutulur (database-per-service).
- Yeni tool'lar mevcut kayıt düzenine eklenir (`tools/__init__.py`, salt-okuma repository).

## 4. Graf (öneri)

```
START → hafiza_oku → rag_check → model ⇄ tools
                                   │
                                   ├─(eylem niyeti)→ eylem_taslagi ──interrupt──► [istemci onayı]
                                   │                        └─ onay/vazgeç ile devam → model
                                   └─→ response_generator → hafiza_yaz → END
```

- **hafiza_oku:** `thread_id` (sohbet) + `user_id` ile checkpointer'dan önceki mesajları ve
  kullanıcının "bildikler" kayıtlarını yükler; sistem mesajına kısa özet olarak eklenir
  ("acı sever, bütçe ₺₺, Moda civarı").
- **eylem_taslagi:** model `propose_reservation` / `propose_group_vote` /
  `propose_raffle_join` araçlarını çağırınca çalışır. Bu araçlar **hiçbir şey yazmaz**;
  yalnız alanları doğrulanmış bir taslak üretir (işletme, kişi, saat seçenekleri — dolu
  saatler kapalı). Sonra `interrupt(taslak)` ile graf durur.
- **İstemci:** taslak kartını gösterir; kullanıcı "Onayla" derse uygulama işlemi yapar ve
  sonucu `Command(resume={"durum":"onaylandi","kod":"LK-4821"})` ile grafa geri verir;
  "Vazgeç" → `{"durum":"vazgecildi"}`. Model sonucu sohbete yazar ("Masan ayrıldı").
- **hafiza_yaz:** yanıt sonrası yeni kalıcı tercihleri çıkarır (kısa LLM çağrısı ya da
  kural tabanlı), kullanıcı onayı gerektirmeyen "bildikler" listesine ekler; Defter'den
  tek tek silinebilir.
- `MAX_TOOL_TURU` korunur; interrupt tur sayacını sıfırlamaz.

## 5. Yeni araçlar (salt okuma)

| Araç | Döner | Kaynak |
|---|---|---|
| `get_active_offers_nearby(lat, lon, km=1)` | kampanya listesi | business-service iç uç (kampanyalar) |
| `get_open_raffles(business_ids?)` | açık çekilişler, katılımcı sayısı | business-service iç uç (çekiliş) |
| `explain_recommendation(item_ids)` | gerekçe maddeleri (profil eşleşmesi, denenmemiş, F/P, etiket sayaçları) | mevcut `get_my_taste_profile` + `get_business_labels` birleşimi |
| `plan_evening(lat, lon, duraklar=["yemek","tatlı","çay"])` | sıralı duraklar, yürüme mesafesi, toplam fiyat | `get_nearby_businesses` + kategori araçları |
| `propose_reservation(business_id, kisi, saat?)` | **taslak** (yazmaz) | rezervasyon müsaitlik iç ucu |
| `propose_group_vote(business_ids, arkadas_ids, sure)` | **taslak** | grup kararı iç ucu (yalnız doğrulama) |
| `propose_raffle_join(raffle_id)` | **taslak** | çekiliş iç ucu |

Fotoğraf: `/send_prompt` isteğine isteğe bağlı `image` alanı; food-classification
servisi (YOLO) çağrılır, en olası 3 sınıf modele "kullanıcının fotoğrafı: ızgara köfte
%93" diye verilir; sonra mevcut kategori araçları çalışır.

## 6. Yanıt sözleşmesi (mobil)

`final_response.type` mevcut değerlere ek olarak:
`recommendation_explained` · `offer_list` · `action_proposal` (+ `action_kind`,
`interrupt_id`) · `action_result` · `vote_status` · `food_recognition` · `evening_plan`.
Her yanıtta `used_tools` zaten var; prototipteki küçük araç etiketleri bunu gösterir
(jüri ve hata ayıklama için; son kullanıcıda gizlenebilir).

Yeni uçlar: `POST /chatbot/resume` (interrupt_id + karar) · `GET /chatbot/memory` ·
`DELETE /chatbot/memory/{kayit}` · `DELETE /chatbot/memory` (tümünü unut) ·
`GET /chatbot/threads` (Defter sohbet listesi).

## 7. Açık kararlar

1. Checkpointer deposu: chatbot servisinin kendi PostgreSQL'i mi (kalıcı, sorgulanabilir)
   yoksa Redis mi (TTL'li, hızlı)? Öneri: PostgreSQL (`langgraph-checkpoint-postgres`),
   çünkü Defter geçmişi kalıcı listeleniyor.
2. "Bildikler" otomatik mi yazılsın, ilk seferde kullanıcıya mı sorulsun? Öneri: otomatik
   + Defter'de görünür ve silinebilir (KVKK: açık metin ve "tüm hafızayı sil").
3. Fraunces fontu Android'e eklenecek mi (K2 dili)? Eklenmezse Tadım'ın sözleri Plus
   Jakarta Sans ExtraBold ile çizilir.

## 8. Önerilen faz sırası (kodlama onayı sonrası)

1. Hafıza (checkpointer + Defter uçları) — en düşük risk, en çok etki.
2. Açıklama + fırsat araçları — salt okuma.
3. Eylem taslakları + interrupt/resume — sözleşme değişikliği, mobil ile birlikte.
4. Fotoğrafla sor + akşam planı.

> Güncel sıra için §13'e bak (hız ve öneri motoru eklendikten sonra).

---

## 9. Öneri sistemi — "iyi bir öneri" nasıl kurulur (2026-10-08 eki)

**İlke: sıralamayı LLM yapmaz, öneri motoru yapar; LLM konuşur ve açıklar.** LLM'e 37
araçla "en iyisini seç" dedirtmek hem yavaş hem tutarsız. Doğru düzen üç katman:

```
ADAY ÜRETİMİ (worker, önceden) → YENİDEN SIRALAMA (istek anında, ms) → LLM (anlatım + gerekçe)
```

1. **Aday üretimi — Öneri Worker'ı (event-driven, cronjob yok).** `stream:star` ve
   `stream:comment` olaylarında kullanıcının aday listesi yeniden hesaplanır ve Redis'e
   yazılır: `oneri:kullanici:{id}` (sorted set, ~200 yemek/işletme). Puan karışımı:
   - **İçerik tabanlı:** damak profili vektörü (kategori ağırlıkları, acı/ızgara/tatlı,
     fiyat bandı) ile yemek/işletme vektörünün benzerliği.
   - **İşbirlikçi:** "senin gibi puan verenler bunu da sevdi"; item-item eş-oluşum (aynı
     kullanıcıların 4+ verdiği yemek çiftleri). Veri azken ağırlığı düşük.
   - **Kalite:** yıldız (Bayes düzeltmeli; 2 oylu 5,0 öne fırlamasın), F/P, BERT etiket
     sayaçları (övgü − şikâyet).
   - **Keşif:** denenmemiş ve yeni açılan işletmelere küçük bonus.
2. **Yeniden sıralama (istek anında, LLM'siz):** mesafe cezası, şu an açık mı, bütçe,
   hassasiyet filtresi (Defter), saat/hava bağlamı, grup modunda üyelerin profil kesişimi.
   **Çeşitlilik:** MMR; üç öneri aynı mutfaktan gelmez.
3. **LLM:** seçilen 3 adayı sohbet diliyle sunar, gerekçeyi skor bileşenlerinden üretir
   ("acı %82 · hiç denemedin · F/P 8,6"), uydurmaz.

**Geri bildirim döngüsü (sahne 17–18):** "Daha çok böyle" / "Bana göre değil + neden"
(uzak · pahalı · bu mutfak değil · zaten gittim) → `stream:chef-geri-bildirim` → worker
profil ağırlığını günceller; aynı oturumda yeniden sıralama hemen uygular ("Öğrendim:
1 km'den uzağı en sona koyuyorum"). Örtük sinyaller de olay olur: karta dokunma,
detayda kalma, rezervasyon (en güçlü sinyal).

**Soğuk başlangıç:** tanışmadaki 3 soru (acı, kimle, bütçe) + semtin en popüler / en
yüksek F/P işletmeleri.

**Ölçüm (`model-olcum`):** çevrimdışı Precision@3 / NDCG@5 (yalnız popülerlik tabanına
karşı); çevrimiçi kart tıklama oranı, "Bana göre değil" oranı, sohbetten rezervasyona
dönüşüm.

## 10. Hız — bugünkü darboğazlar ve çözümler

Bugünkü akış (`graph.py`) araç kullanan tipik bir soruda **sıralı** çalışır:
embedding (rag_check) → LLM (37 araç şemasıyla) → araç(lar) → LLM (dur kararı) → LLM
(response_generator). Yani **1 embedding + 3 LLM turu**. Etkisine göre:

| # | Değişiklik | Kazanç (tahmini) |
|---|---|---|
| 1 | **response_generator'ı kaldır:** son model turunun metnini doğrudan akıt; yapısal veri zaten `final_response`'ta | 1 LLM turu (~1–2 sn) — en büyük tek kazanç |
| 2 | **Prompt önbelleğini çalıştır:** konum ve RAG notları şu an sistem mesajının içine ekleniyor, önek her istekte değişiyor ve OpenAI'nin otomatik önek önbelleği (≥1024 token) tutmuyor. Sabit kısım (talimat + araç şemaları) başta, değişkenler ayrı mesajda sonda | ilk token gecikmesi ve maliyet ↓ |
| 3 | **Niyet yönlendirici + araç alt kümesi:** kural/regex + küçük sınıflandırıcıyla niyet bul, modele 37 yerine ~6–8 araç bağla | giriş tokenı ↓, araç seçimi isabeti ↑ |
| 4 | **RAG'i koşullu ve paralel yap:** yalnız "uygulama nasıl çalışır" niyetinde; gerekirse model çağrısıyla `asyncio.gather` | 1 embedding gidiş-dönüşü |
| 5 | **Araç sonucu önbelleği** (cache rolündeki Redis): `arac:{ad}:{args-hash}:{geohash6}`, TTL 2–10 dk; damak profili TTL 1 sa | araç süresi ms'ye iner |
| 6 | **Hazır öneri listesi (§9 worker):** "bana öner" Redis'ten okunur | araç turları ↓ |
| 7 | **Hızlı yol:** bazı çipler (Fırsat var mı?, Yakınımda) LLM'siz: araç + şablon cümle | 0 LLM |
| 8 | **Algılanan hız:** `astream_events` ile araç adımlarını UI'ya akıt (sahne 19), iskelet kart hemen, metin kelime kelime | bekleme hissi ↓↓ |
| 9 | **Ses:** STT `gpt-4o-mini-transcribe` kalır; TTS cümle cümle akar, ilk cümle hazır olunca çalar | sesli yanıt ~1 sn erken başlar |

Ölçüm: düğüm başına süre logu (rag / model / tools / response) + `yuk-testi` ile p50/p95.
Hedef: ilk kelime < 1 sn, araçlı tam yanıt p95 < 3 sn.

## 11. Hafıza — oturumda mı, kalıcı mı? İkisi, ayrı katmanlarda

- **Kısa vade (oturum) → Redis checkpointer.** `thread_id` = sohbet, TTL 24 sa. Son 10–12
  mesaj + gerisi için yürüyen özet (mesaj eşiği aşınca özet düğümü). Hızlı ve prompt'u
  küçük tutar; "ikinci yer neydi?" gibi takip soruları buradan çözülür.
- **Uzun vade (kullanıcı) → PostgreSQL, worker yazar.** "Bildikler" (acı sever, laktoz
  hassasiyeti, genelde 2 kişi) istek yolunda yazılmaz: yanıttan sonra
  `stream:chef-hafiza` olayı → Hafıza Worker'ı çıkarır ve chatbot servisinin kendi
  tablosuna yazar (proje kuralı: iş mantığı event-driven worker'da). İstek başında tek
  okuma, Redis'te önbellekli.
- Defter ikisini gösterir: sohbetler (kısa vade özetleri arşivlenince) ve bildikler
  (tek tek silinebilir; "tümünü unut" → KVKK).

§7'deki 1. açık karar bununla güncellendi: **oturum Redis, kalıcı PostgreSQL.**

## 12. Ek özellik fikirleri (öncelik sırasıyla)

1. **Sesli okuma + eller serbest** (sahne 20, Defter anahtarı) — `/speak` ucu var; cümle akışı + karaoke vurgusu.
2. **Bağlamsal açılış** (sahne 21) — hava + saat + konum; yağmurda kapalı mekân, gece açık yerler. Hava sonucu 30 dk önbellek.
3. **Hassasiyet / diyet filtresi** — laktoz, gluten, vejetaryen, helal; yeniden sıralamada sert filtre, kartta rozet.
4. **Grup damak birleştirme** — grup kararında üyelerin profil kesişiminden aday.
5. **İşletme sayfasında "Tadım'a sor"** — o işletmenin menüsü bağlamında soru ("acısız ne var?").
6. **Bütçe takibi** — "bu ay dışarıda ₺2.400" özeti; bütçe aşılınca daha hesaplı öneri.
7. **Proaktif bildirim** — çekiliş sonucu, favori yerde yeni kampanya (yalnız izinle).
8. **Sohbetten yorum yazdırma** — "Adana çok iyiydi, porsiyon küçüktü" → yıldız/F-P/yorum taslağı, onaylı (eylem kartı deseni).

## 13. Güncel faz önerisi

1. **Hız** (§10 madde 1, 2, 4, 5, 8) — mevcut davranışı değiştirmeden; önce/sonra p95 ölçümü.
2. **Oturum hafızası** (Redis checkpointer + özet) — takip soruları.
3. **Öneri worker'ı + geri bildirim** (§9) — `stream:chef-geri-bildirim`, Redis aday listesi.
4. **Uzun vadeli hafıza + Defter** (§11).
5. **Eylem taslakları + interrupt/resume** (mobil ile birlikte).
6. **Ses akışı, bağlam, fotoğraf, akşam planı.**

## 14. Ekran kapsamı (2026-10-09)

Prototip 49 sahne; Figma iki pano. 2. panoda ilk kez çizilenler:
- **İşletme Chef'i** (işletme alt menüsündeki Chef sekmesi): haftalık özet, puan düşüş analizi
  (trend + BERT etiketleri), kampanya taslağı (onaylı yayın), rakip tablosu, menü performansı.
  Yeni araç ihtiyacı: `get_rating_trend`, `get_review_samples` (salt okuma, işletmenin kendi
  verisi; JWT'deki işletme kimliğiyle sınırlı).
- İzinler/kimlik: konum yok, mikrofon izni, ses anlaşılmadı, misafir.
- Eylem hataları: saat doldu (yeniden taslak), iptal/değiştir (tehlikeli eylem kesik kırmızı),
  çekiliş sonucu (bildirimden), grup arkadaş yok / berabere, fotoğraf düşük güven.
- Geçmiş ve hafıza: sohbet listesi + arama + kaydırıp sil, eski sohbete dönüş, tümünü sil
  onayı, hafıza kapalı.
- Sistem: uzun sürüyor, 429 otomatik yeniden deneme + önbellek, kapsam dışı soru, boş sonuç.
- Yanıt tipleri / girişler: yemek karşılaştırma, ilçe seçimi, bildirimden açılış,
  işletme sayfasından "Tadım'a sor", öneriyi paylaş.

---

## 15. KESİN KARARLAR (grilling, 2026-10-09) — kodlama bu bölüme göre yapılır

Önceki bölümlerdeki öneriler bununla çelişirse **bu bölüm geçerlidir.**

**Kapsam dalgaları**
- **v1:** hız · oturum hafızası · kişisel öneri + "Bana göre değil" geri bildirimi · "Neden
  bunlar?" açıklaması · sesli okuma iyileştirmesi (karaoke, cümle akışı; `/speak` zaten var) ·
  durum ekranları (izin, uzun sürüyor, servis yoğun, kota doldu, kapsam dışı, boş).
- **v2:** sohbetten onaylı eylemler (rezervasyon, grup, çekiliş) · kalıcı hafıza + Defter · fırsat aracı.
- **v3:** işletme Chef'i (kimlik.py'ye rol + isletme_id) · fotoğrafla sor · akşam planı · bağlam · paylaş.

**Hız (v1)**
- Hedef (sunucu tarafı, gerçek OpenAI) — **2026-10-09'da başlangıç ölçümüyle güncellendi:**
  **ilk geri bildirim** (ilk `durum` olayı) p95 < 1,5 sn · **ilk kelime** p95 < 5 sn · **araçlı tam
  yanıt** p95 < 7 sn · sohbet başına maliyet artmaz · araç isabeti ≥ %90 (başlangıç).
  (İlk hedef "ilk kelime < 1,5 sn" ölçümsüz konmuştu; araçlı soruda en az bir LLM turu kaçınılmaz.)
- Yapılacak: (a) response_generator kaldır · (b) konum/RAG sistem mesajından ayrılsın (önek
  önbelleği) · (c) RAG koşullu + paralel · (d) araç sonucu önbelleği · (e) akış zaten var →
  mobilde adım listesi + iskelet kart.
- **Niyet yönlendirici + araç alt kümesi v1'e alındı** (ölçüm: sürenin çoğu 37 araç şemalı model turlarında); isabet altın setle korunur. Ertelenen: LLM'siz hızlı yol (v2).
- Model: `gpt-4o-mini` kalır.
- Temizlik: docker-compose'da chatbot `depends_on: postgres` kalıntısı kaldırılır.

**Önbellek süreleri:** genel listeler 10 dk · yakınımdaki 2 dk (~150 m karesine yuvarlanmış
konum) · kişisel 10 dk, kullanıcı puan/geri bildirim verince silinir · karşılaştırma ve tek
işletme 5 dk. Kullanıcı kimliği yalnız kişisel araç anahtarında.

**Oturum hafızası:** kendi basit depomuz (LangGraph Redis checkpointer Redis Stack ister).
`chef:oturum:{kullanıcı}:{sohbet_id}` · redis-cache · 24 sa · son 12 mesaj + özet · `sohbet_id`
sunucu üretir, `sonuc` olayında döner, mobil geri gönderir · özetleme yanıttan SONRA arka planda.

**Kalıcı hafıza (v2) ve KVKK:** ilk tanışmada açık rıza; evet → kendiliğinden yazar, Defter'den
silinir; hayır → yalnız oturum hafızası. Hassasiyet/alerji (özel nitelikli veri) yalnız
kullanıcının elle girdiği alan; Tadım çıkarmaz.

**Öneri motoru (v1):** menu servisindeki mevcut SQL genişletilir, worker yok. Skor bileşenleri:
kategori uyumu, Bayes yıldız, F/P, BERT övgü−şikâyet, denenmemiş bonusu, varsa mesafe. Aynı
kategoriden en çok 1 öneri. Yeni tablo `oneri_geri_bildirim` (menu servisi): "Bana göre değil"
→ 30 gün önerilmez; "uzak"/"pahalı" → sıralama cezası. Ertelenen: aday worker'ı, işbirlikçi filtre.
**Açıklama:** menu servisi skor bileşenlerini döner; LLM yalnız cümleye çevirir, yeni gerekçe
uyduramaz (altın sette "uydurma yok" kontrolü).

**Mobil sözleşme (v1, hepsi isteğe bağlı alan — eski sürüm bozulmaz):** `sonuc.sohbet_id` ·
öneri öğelerinde `gerekce[]`, `skor` · ~~`POST /chatbot/geri-bildirim`~~ → **`POST /menu-api/menu/for-you/feedback`** (§18) · hata kodları
`kota_doldu`, `servis_yogun`, `kapsam_disi`. Mobil: adım listesi + iskelet, öneri kartında geri
bildirim + "Neden?", karaoke, durum ekranları, Fraunces.

**Kota:** 30 soru/saat kalır; son 3 soruda uyarı, dolunca kota ekranı + yenilenme zamanı.

**Değerlendirme ve test (kodlamadan önce ilk iş):** 30 soruluk Türkçe altın set (beklenen araç,
uydurma yok) · `scripts/chef_olcum.py` (ilk kelime, toplam süre, araçlar, token → `tests/olcum/`
tarihli JSON) · düğüm süresi logu · pytest (graf, önbellek anahtarı, hafıza TTL, olay sırası).
Eşik: araç isabeti başlangıcın altına düşmez, uydurma 0. Mevcut 73 chatbot testi yeşil kalır.

**Tasarım:** yalnız Chef'te Fraunces (Tadım sözleri ve kart başlıkları) — profile istisna.

**Doğrulanan olgular (keşif):** chatbot DB'ye bağlanmıyor, business/menu iç uçlarını internal
token ile HTTP'den çağırıyor (sınır ihlali yok) · SSE olayları token/durum/sifirla/sonuc/hata/bitti
· mobil birincil yolu stream, transcribe ve /speak kullanılıyor · JWT'de role ve isletme_id var
ama chatbot kullanmıyor · puan verisi `menu_stars`, `price_performance`, `menu_items.category_ids`,
`menu_comments.labels` · chatbot için 73 test var.

**Sonraya kalan kararlar (v2/v3 başlarken):** eylem uçlarının mobil akışı, işletme Chef'inin
veri yetkisi ayrıntısı, hava durumu servisi seçimi.

## 16. Başlangıç ölçümü (2026-10-09, `tests/olcum/20261009-1009-baslangic.json`)

Yerel yığın, ısınmış servis, gerçek `gpt-4o-mini`, 30 soru, 0 hata.

| Ölçü | Değer |
|---|---|
| İlk kelime p50 / p95 | 7,3 / 11,4 sn |
| Araçlı tam yanıt p50 / p95 | 9,8 / 13,4 sn |
| Araçsız yanıt p50 | 3,8 sn |
| Araç isabeti | %90 (Y02 fiyat aralığı, K03 ilçe→il, P03 kişisel öneri kaçtı) |
| LLM çağrısı / soru | 2,77 |
| Token / soru | 8.864 giriş (4.851 önbellek), 387 çıkış |

Düğüm ortalaması: model 3,9 sn (2 tur, ~9k token/tur — 37 araç şeması) · response_generator
1,7 sn · araçlar 0,35 sn · RAG 0,3 sn (soğuk başlangıçta 20,6 sn — vektör deposu ilk açılış).
İlk kelime geç: metin yalnız response_generator'dan akıyor; modelin ikinci turunun yazdığı
cevap atılıyor.

### 16.1 Ölçüm düzeltmesi ve hız fazı sonucu (2026-10-09)

**Ölçüm hatası:** betik `localhost` kullanıyordu; Windows'ta httpx IPv6 denemesiyle her isteğe
~2,8 sn ekliyordu (sunucunun ilk baytı 4 ms). Yukarıdaki 16. bölüm sayıları bu sabit gecikmeyi
içerir. Betik artık `127.0.0.1` kullanıyor. Adil karşılaştırma için eski kod (774a5ba) ayrı bir
git çalışma kopyasında 8018'de açıldı; eski ve yeni kod AYNI saatte arka arkaya ölçüldü.

| Ölçü | Eski kod (`…1037-baslangic-temiz`) | Yeni kod (`…1039-hiz2-temiz`) | Hedef |
|---|---|---|---|
| İlk geri bildirim p50 / p95 | 2,1 / 3,0 sn | **0,9 / 1,48 sn** | p95 < 1,5 ✅ |
| İlk kelime p50 / p95 | 5,5 / 11,6 sn | **3,0 / 4,8 sn** | p95 < 5 ✅ |
| Araçlı tam yanıt p50 / p95 | 8,8 / 13,6 sn | **4,8 / 7,6 sn** | p95 < 7 ❌ (0,6 sn açık) |
| Araçsız yanıt p50 | 2,2 sn | 2,6 sn | — |
| Araç isabeti | %93,3 | **%100** | ≥ %90 ✅ |
| LLM çağrısı / soru | ~2,77 | 2,03 | — |
| Token / soru | ~8.900 giriş, ~390 çıkış | 4.968 giriş, 229 çıkış | maliyet artmaz ✅ (≈ %45 düşüş) |

Yapılanlar: response_generator kaldırıldı (model son turu akıtıyor) · sabit sistem mesajı +
ayrı bağlam mesajı (önek önbelleği) · açılışta RAG ısınması (soğuk ilk soru 20 sn → yok) ·
araç sonucu önbelleği (rastgele araçlar hariç; kişisel 60 sn — olay dinlenmediği için) · niyet
yönlendirici (kural tabanlı; eşleşme yoksa tüm araçlar) · istek anında "düşünüyor" durumu ·
ölçüm kancası (`CHATBOT_OLCUM=1`). RAG "koşullu + paralel" YAPILMADI: ısınmış RAG 0,2–0,4 sn,
risk/kazanç oranı düşük.

En yavaş sorularda süre modelin son turunda (cevap yazımı, ~200-300 çıkış tokenı). Kalan 0,6 sn
için seçenek: son tur için çıkış sınırı (max_tokens ~180) — cevap kalitesini etkileyebilir,
karar kullanıcıda. Yönlendirici kuralları altın setle denetlendi; set dışı sorularda isabeti
canlı loglardan izlemek gerekir (uyuma risk).

### 16.2 Hız fazı kapanışı (2026-10-09, `tests/olcum/20261009-1048-hiz3.json`)

Kalan açık `max_tokens` OLMADAN kapatıldı: talimat "en fazla 2 kısa cümle, madde işareti yok"
yapıldı; fiyat araçlarının docstring'leri netleştirildi ("fiyat sınırı söylenirse HER ZAMAN
get_foods_by_price_range; get_cheapest_foods sınır uygulamaz").

| Ölçü | Eski kod | Son | Hedef |
|---|---|---|---|
| İlk geri bildirim p95 | 3,0 sn | ~1,5 sn | < 1,5 |
| İlk kelime p95 | 11,6 sn | **3,5 sn** | < 5 ✅ |
| Araçlı tam yanıt p95 | 13,6 sn | **5,8 sn** | < 7 ✅ |
| İsabet | %93,3 | **%100** (veri kontrolü dahil) | ≥ %90 ✅ |
| Token / soru | ~8.900 / ~390 | 4.958 / 140 | maliyet ↓ ✅ |

**Bulgu — "doğru görünen yanlış cevap":** kısaltma denemesinde model Y02'de en ucuzlar aracını
çağırıp "100-200 TL arası" deyip 55 TL'lik yemek listeledi; eski uydurma kontrolü yalnız araçsız
cevaplara bakıyordu. Altın sete `kontrol` alanı eklendi (`fiyat_araligi`, `veri_var`); betik
dönen veriyi de denetliyor. Docstring düzeltmesinden sonra Y02 5/5 doğru.

Ara ölçüm dosyaları (localhost gecikmeli ve deneme koşuları) silindi; kalanlar:
başlangıç (localhost, §16), eski/yeni temiz karşılaştırma (§16.1), kapanış (bu bölüm).

## 17. Oturum hafızası (v1, 2026-10-09) — kodlandı

`services/chatbot/oturum.py` · `tests/test_chef_oturum.py` (8 test) · ölçüm `tests/olcum/20261009-1105-oturum2.json`

- Depo `chef:oturum:{kullanıcı}:{sohbet_id}` (cache Redis, 24 sa), son 12 mesaj + taşanın arka
  plan özeti. Anahtarda kullanıcı kimliği var: başka kullanıcı aynı sohbet_id ile okuyamaz (test).
- `PromptRequest.sohbet_id` / `PromptResponse.sohbet_id` (isteğe bağlı). Sunucu üretir; istemci
  geri yollamazsa her soru yeni sohbet — **mobil `sohbet_id`'yi göndermeye başlayana kadar hafıza
  devrede değil** (eski davranış korunur).
- Asistan turu geçmişe kart adları + işletme kimlikleriyle yazılır ("kullanıcıya gösterme" notuyla);
  talimata TAKİP SORULARI kuralı eklendi. Testler bir hatayı yakaladı: kart özeti yemek kartında
  işletme adını yazıyordu (ad önceliği düzeltildi).
- Altın set 34 soru (T01–T04 takip senaryoları, `devam` alanı). Bulgu: T04 "bunların en ucuzu"
  ilk denemede tüm işletmelerden en ucuzları getiriyordu (metin doğru, kartlar yanlış) →
  `tek_isletme` veri kontrolü eklendi; işletme kimlikleri + kuralla düzeldi.

| Ölçü | Hız kapanışı (30 soru) | Oturum (34 soru) | Hedef |
|---|---|---|---|
| İlk kelime p95 | 3,5 sn | 4,1 sn | < 5 ✅ |
| Araçlı tam yanıt p95 | 5,8 sn | **8,9 sn** (önceki koşu 6,7) | < 7 ❌ |
| İsabet (veri kontrolü dahil) | %100 | %100 | ≥ %90 ✅ |

p95 açığının nedeni: OpenAI tur süresi bu koşuda %20 yüksek (1,42 → 1,70 sn) ve en yavaş sorular
3 LLM turlu (ad → id → menü). **Öneri (sonraki iş):** `get_foods_by_business` / `get_cheapest_foods`
işletme ADINI da kabul etsin, kimliği araç içinde çözsün → bu sorularda bir LLM turu (~1,5 sn) kalkar.

### 17.1 Ad → kimlik turu kaldırıldı (2026-10-09, `tests/olcum/20261009-1115-ad-kimlik.json`)

`tools/common.py:isletme_idleri` — menü, en ucuz, fiyat aralığı, işletme karşılaştırma ve yorum
etiketleri araçları `business_names` de alır; ad araç içinde çözülür (önce tam ad, bulunamazsa ad
araması; uydurma ad → boş). Talimatta "işletme adı geçen sorularda get_business_id_by_name
ÇAĞIRMA" kuralı; karşılaştırma tek adım. 4 yeni test (`test_chatbot_tools.py`).

| Ölçü | Oturum koşusu | Bu koşu | Hedef |
|---|---|---|---|
| Araçlı tam yanıt p50 / p95 | 4,6 / 8,9 sn | **4,0 / 6,96 sn** | p95 < 7 ✅ |
| İlk kelime p95 | 4,1 sn | 4,0 sn | < 5 ✅ |
| 3+ LLM turlu soru | 4 | 2 | — |
| İsabet | %100 | %100 | ≥ %90 ✅ |

LLM tur süresi iki koşuda aynı (1,70 / 1,67 sn) → kazanç gerçek, OpenAI dalgalanması değil.
I02 (yorum etiketleri) hâlâ önce kimlik arıyor; sonuç doğru, bir tur fazla. p95 hedefe çok yakın
(0,04 sn pay): OpenAI'nin yavaş bir saatinde aşılabilir.

## 18. Öneri motoru v1 (2026-10-09) — kodlandı

**Karar değişikliği:** geri bildirim ucu Chef'te değil **menu servisinde**:
`POST /menu-api/menu/for-you/feedback` (kullanıcı JWT'si, 204). Neden: tablo menu_db'de ve öneri
sorgusuyla birlikte okunuyor; Chef'e koysaydık ya menu_db'ye yazan bir chatbot ya da fazladan bir
iç uç gerekirdi. Chef'teki öneri kartı da "Senin için" rafı da aynı ucu çağırır.

- **Tablo** `oneri_geri_bildirim` (menu_db, `20261009120000`): kullanıcı × yemek tek satır, son
  karar geçerli (upsert). `begen` | `begenme` + neden `uzak`/`pahali`/`mutfak`/`gittim`.
  Hesap silmede (KVKK) satırlar silinir.
- **Skor** (`menu_repo.recommend_for_user`, istek anında, worker/önbellek yok):
  `0,40 kategori uyumu + 0,30 Bayes yıldız/5 + 0,15 F/P/10 + 0,15 (iyi+1)/(iyi+kötü+2) +
  0,05 yeni işletme − 0,25 "uzak" işletme − 0,25 "pahalı" eşiği üstü`.
  "Daha çok böyle" kategoriye +, "bu mutfak değil" −. "Bana göre değil" 30 gün, "gittim" kalıcı
  dışlar. Aynı kategoriden en çok 1 öneri. Mesafe bileşeni yok (konum business_db'de).
- **Gerekçe** (`routers/menu.py:oneri_gerekcesi`): skor bileşenlerinden deterministik maddeler
  ("Sevdiğin kategoriden: İskender (uyum %80)", "4,6 yıldız, 38 oy", "Fiyat/performans 8,4",
  "12 olumlu yorum", "Bu işletmeyi henüz denemedin"). `/menu/for-you` ve iç uç `skor` +
  `gerekce[]` döner (isteğe bağlı alanlar; eski mobil bozulmaz).
- **Chef:** `/recommendations` araç önbelleğine girmez (geri bildirim hemen yansısın);
  `recommend_for_me` açıklaması ve talimat: "neden bunlar" sorusunda yalnız `gerekce` maddeleri.
  Yönlendiricide `kisisel` niyetine "neden bunlar/bunu", "önerdi" eklendi.
- **Not:** `menu_statistic` sırası koda göre **[kötü, iyi, belirsiz]**;
  `20260728120700_create_menu_stats.sql` yorumundaki "[olumlu, fiyat_problemi, belirsiz]" eski.
- **Testler:** `tests/test_oneri_motoru.py` (11) + önbellek istisnası (`test_chef_hiz.py`).
- **Ertelenen:** aday worker'ı, işbirlikçi filtre, mesafe bileşeni, mobil kart düğmeleri (ayrı repo).


**Ölçüm** (`tests/olcum/20261009-1152-oneri.json`): isabet %100 (34/34), P03/P04
`recommend_for_me` ile gerekçe maddelerinden cevap verdi. Araçlı p50 4,4 sn ama **p95 10,6 sn
(hedef 7 aşıldı)**. Sebep öneri kodu değil: 8 soruda model "en fazla 2 cümle, madde yok"
kuralını çiğneyip uzun liste yazdı (G03 435 çıkış token, önceki koşuda 121); aynı sorun önceki
koşularda 5–6 soruda vardı. Ayrıca OpenAI bu saatte yavaştı (rag_check p50 233 → 328 ms).

### 18.1 Yanıt uzunluğu düzeltmesi (2026-10-09, `tests/olcum/20261009-1209-kisa-cevap2.json`)

`graph.py:_KISA_CEVAP`: araç sonucundan sonra mesaj listesinin SONUNA kısa bir hatırlatma
(önce gereken araç varsa onu çağır; sonra en fazla 2 cümle, liste/görsel/bağlantı yok). Sona
eklendiği için sabit önek ve önbellek bozulmaz, state'e yazılmadığı için oturum geçmişine girmez.
`max_tokens` konmadı: cümleyi ortadan keserdi. İlk sürüm ("yalnız 2 cümle") I02'de modeli kimlik
aracından sonra durdurdu; "önce gereken aracı çağır" eklenince düzeldi.

| Ölçü | Öneri koşusu | Bu koşu | Hedef |
|---|---|---|---|
| Araçlı tam yanıt p50 / p95 | 4,4 / 10,6 sn | **3,7 / 6,3 sn** | p95 < 7 ✅ |
| İlk kelime p95 | 4,4 sn | 4,1 sn | < 5 ✅ |
| Ortalama çıkış token | 171 | 76 | — |
| 150+ token yanıt | 8 soru | 1 (R02, RAG açıklaması) | — |
| İsabet | %100 | %100 | ≥ %90 ✅ |

## 19. Durum ekranları, kota ve sesli okuma — backend (2026-10-09)

Hepsi **isteğe bağlı alan**; eski mobil sürüm yok sayar.

- **`PromptResponse.durum`** (`send_prompt` ve SSE `sonuc`): `kapsam_disi` | `bos` | null.
  `type` enum'una eklenmedi (eski istemci bilinmeyen type'ta kart çizemezdi).
  - `kapsam_disi`: talimattaki KAPSAM kuralı; model cevabın başına `[KAPSAM_DISI]` yazar,
    `graph._son_cevap` işareti atar. Akışta `sor_akis` metnin başını işaretin öneki olduğu sürece
    tutar, işaret istemciye hiç sızmaz (parçalı gelse de).
  - `bos`: araç çalıştı, liste tipi sonuç boş.
- **`PromptResponse.kota`**: `{limit, kalan, yenilenme_s}` (`shared/ratelimit.kota_durumu`, sayacı
  artırmadan okur). Mobil: kalan ≤ 3 uyarı, 0 kota ekranı. 429'da `X-Hata-Kodu: kota_doldu` ve
  `Retry-After` artık pencerenin **gerçek** kalan süresi (önce hep 3600 yazıyordu).
- **Hata kodları** (`routers/chatbot._hata_siniflandir`): OpenAI RateLimit/Timeout/Connection/5xx →
  `servis_yogun` (send_prompt: 503 + `X-Hata-Kodu` + `Retry-After: 20`; SSE `hata`: `kod`,
  `tekrar_s`). Yapılandırma → `yapilandirma` (503), diğerleri → `genel` (502). Eski `detail`
  metinleri korunur; yalnız `servis_yogun` yeni mesaj taşır.
- **`/chatbot/speak`**: ses OpenAI'den **parça parça akar** (ilk ses daha erken), gövdeye `hiz`
  (0,5–2,0; tasarımdaki 1,25×). Karaoke vurgusu mobilde cümle sınırından hesaplanır; yanıtlar
  artık ≤ 2 cümle (§18.1) olduğu için cümle başına ayrı TTS çağrısı gerekmedi (kota da yenmez).
- **Temizlik:** docker-compose'da chatbot'un `postgres`/`migrate` bağımlılığı kaldırıldı.
- **Testler:** `tests/test_chef_durum.py` (11).
- **Mobil:** durum ekranları 27–30, 41–44 bu alanlarla çizilir (mobil repo, ayrı iş).

## 20. Telefon testi ve v1 kapanışı (2026-10-09, Galaxy A13, `tests/olcum/20261009-1402-chef-bitis9.json`)

Telefonda baştan sona denendi; bulunan hatalar ve çözümleri:

| Belirti | Kök neden | Çözüm |
|---|---|---|
| "yakınımda" → "number error", "bağlantı koptu" | Mobil `ChatBotItem.distance_m` Int, sunucu 185.68 gönderiyor; Gson patlıyor, mobil bunu bağlantı hatası diye gösteriyor | Sunucu tam sayı metre (`repository/business_repo.nearby`); mobil `Double`; `sonuc` ayrıştırılamazsa metin yine gösterilir (`SseOkuyucu.sonucuCevir`) |
| Türkçe harfsiz soru ("yakinimda") yavaş | Yönlendirici eşleşmiyor, 33 araç bağlanıyor | `yonlendirici._sadelestir`: soru ve desen ı/ş/ğ/ü/ö/ç sadeleştirilip ikinci kez denenir |
| "en iyi kebap" → uydurma işletme | "kebap" kategori değil; araç boş dönünce model boşluğu uyduruyordu | `get_category_id_by_name` kategori yoksa yemek ADINDA arar, gerçek veriyi döner; o da yoksa "UYDURMA" notu |
| Yanıtta `- madde`, `**kalın**` | Model kuralı çiğniyor, mobil düz metin çiziyor | `graph._sade_metin`: son metinden markdown işaretleri atılır |
| "Hangi işletme / hangi şehir?" geri sorusu (K03, K06, Y02) | Talimat yetmiyor | Talimat + korkuluk: niyeti belli soruda araçsız geri soru → aynı tur `tool_choice="required"` ile bir kez. Konumsuz "yakınımda" hariç (semt sorması doğru; zorlanınca rastgele ilçe seçiyordu, K02) |
| Yorum sorusu fazladan tur (I02) | Kimlik aracı kümede | "yorum" niyetinde `get_business_id_by_name` çıkarılır |
| Enter göndermiyor | `imeAction` yok | `ImeAction.Send` + `onSend` (klavyede "Gönder") |
| "Bana göre değil" nedenleri kesik | Liste kaymıyordu | Neden açılınca da en alta kayılır |
| Ham araç adı / ölçüm hapı kullanıcıya görünür | — | Yalnız `BuildConfig.DEBUG` |
| Sesli okuma | — | Hız 1×/1,25×/1,5× (yerel `PlaybackParams`, yeni TTS isteği yok) + karaoke (okunan cümle altı çizili, karakter oranıyla) |
| Sekme değişince sohbet siliniyor | `ChatBotViewModel` nav girdisine bağlıydı; sekme geçişinde yok ediliyordu | `NavGraph`: Activity kapsamı (`key="chef"`); sohbet uygulama açık kaldıkça durur |

**Ortam notları (koddan değil):**
- **Kaspersky** Docker → OpenAI TLS'ini aralıklı bozuyor (6 bağlantıda 2). Telefonda "servis yoğun" /
  "bağlantı koptu"nun bir kısmı ve ölçümdeki 13 sn p95 bundan; host'ta ölçülen p95 6,3 sn (§18.1).
  Çözüm kullanıcıda: Kaspersky'de `api.openai.com` için şifreli bağlantı taraması istisnası.
- USB kablo yeniden bağlanınca `adb reverse` silinir → uygulama gerçekten bağlanamaz ("bağlantı
  koptu" doğru mesaj). `adb reverse tcp:8080 tcp:8080` yeniden çalıştırılır.

**Altın set (37 soru, Docker yığını):** 36/37 doğru araç; tek hata Kaspersky kaynaklı bağlantı.
Uydurma şüphesi yalnız R01 (RAG açıklaması, sezgisel kontrolün yanlış alarmı; önceki koşularda da var).

**İkinci telefon turu (14:09–14:20):** yakınımda + otomatik yeniden deneme (servis yoğun, Kaspersky
anında tetiklendi, geri sayım sonrası yanıt geldi) · "ikincisinin menüsü" (oturum hafızası) ·
mikrofon izni reddi kartı · "Neden bunlar?" · sekme geçişinde sohbetin korunması — hepsi çalıştı.
Kalan küçük kusur: sekmeye dönüşte liste en alta kaymıyor.

**v1 durumu:** kapandı. Telefonda doğrulanan: öneri kartı + geri bildirim, akış/adım listesi, kapsam
dışı, uzun sürüyor, kota uyarısı ve kota ekranı (ödül bonusuyla), "Tekrar dene", yakınımda, sesli
okuma hız + karaoke. Doğrulanmayan: servis yoğun geri sayımı (yalnız Kaspersky anında tetiklenir),
konum izni reddi kartı, ses anlaşılmadı kartı, Tadım animasyonları (yapılmadı, mevcut pozlar).

## 21. Faz 13 — v2/v3 (2026-10-09 başladı)

Kullanıcı: "production'a çıkarma hariç diğer bütün yapıları yap". Fazlar `RAKIP_ANALIZI.md` Faz 13.

**Mimari kararlar (kullanıcı onayı):**
- **Kalıcı hafıza user_db'de.** Defter (Tadım'ın bildikleri) ve sohbet geçmişi kullanıcıyla birlikte
  okunur; Chef DB'ye bağlanmaz, user servisinin iç uçlarını çağırır. KVKK hesap silme zaten user
  servisinden geçtiği için yeni bir silme ayağı gerekmez. Reddedilen: chatbot'a kendi DB'si.
- **#55 izleme `--profile tracing` arkasında Jaeger.** RAM dar (16 GB makinede Docker 8 GB, AI
  servisleriyle boş bellek 1 GB'a iniyor); profil kapalıyken servisler iz göndermez.

**F13.1 — Tadım animasyonları (`ChefBilesenleri.ChefTadim`):** maskot her poz için tek parça
görsel; Figma'daki kapak/topuz ayrı katman değil. Hareketler gövdeye, ışıklar bindirilen katmana
uygulandı: Düşünüyor topuz parıltısı 0,8 Hz · Hazırlıyor −6 px/−3° 600 ms · Servis (kartlı her
cevap) sol alt menteşeden −26 px/−9° 820 ms + ışık 1100 ms, yay (0,55/380) ile dönüş · Eyvah ±5 px
420 ms · Dinliyor scaleY +%3,5 · Anlamadım +12° yay. Sistem animasyonları kapalıysa yalnız ışık.


## 22. Chef eylemleri (#88, Faz 13.3) — 2026-10-09

**Karar: Chef YAZMAZ, taslak önerir; onay ve yazma mobilde, kullanıcının JWT'siyle.**
`propose_reservation` uygun-saat ucunu çağırıp `rezervasyon_taslak` kartı döner; "Onayla ve ayır"
mevcut `POST /business-api/businesses/{id}/rezervasyon` ucuna gider, 409'da kart "saat az önce
doldu" (Figma 31) hâline geçip alternatif saat çiplerini gösterir. İptal de kart → onay → mevcut
`DELETE /rezervasyonlarim/{id}`. Gerekçe: Chef salt okunur kalır, model kullanıcı görmeden yazma
tetikleyemez; LangGraph interrupt + checkpointer (Redis Stack ister) gerekmedi. Reddedilen:
Chef'in iç uçla rezervasyon oluşturması (yetki kullanıcı adına modelde olurdu).

- Araçlar (`tools/eylem_tools.py`, 33 → 37): `propose_reservation`, `get_my_reservations`,
  `get_my_raffles`, `get_deals_nearby`. Yönlendiricide yalnız `rezervasyon`/`cekilis`/`firsat`
  niyetinde bağlanır.
- Business iç uçları (`routers/chef_ic.py`): kullanıcının rezervasyonları, çekiliş özeti
  (katıldıkları + kuponlar), yakındaki fırsatlar (kampanya + çekiliş).
- Yeni yanıt tipleri: `rezervasyon_taslak`, `rezervasyon_listesi`, `cekilis_listesi`, `firsat_listesi`.
- Bağlama **BUGÜN** (UTC+3, tzdata gerekmez — Türkiye yıl boyu +3) eklendi: "yarın 20:00" çözülür.
- Eylem kartları önbelleğe girmez (`onbellek._TAZE`): az önce dolan saat bayat gösterilmesin.
- Testler: `tests/test_chef_eylem.py`.

## 23. Chef kalıcı hafıza (Faz 13.4) — 2026-10-09

**Karar (kullanıcı): user_db.** Tablolar `chef_hafiza` (rıza), `chef_defter`, `chef_sohbet`,
`chef_mesaj` (`services/user/migrations/20261009150000_chef_hafiza.sql`).

- **Açık rıza:** `acik=false` iken Chef'in hiçbir yazması işlemez (repository'de tek yerde
  zorlanır). `soruldu` ayrı: hiç sorulmadıysa mobil ilk tanışmada sorar.
- **Hassasiyet** (alerji vb.) yalnız kullanıcı elle girer; Tadım çıkaramaz (şema + DB CHECK).
  Elle girilen hassasiyet rıza yokken de Chef bağlamına girer — alerjiyi bilip yok saymak tehlikeli.
- **Akış** (`services/chatbot/hafiza.py`, best-effort, 3 sn zaman aşımı): soru öncesi Defter özeti
  geçmişin başına sistem mesajı olarak girer (graph imzası değişmedi); cevaptan sonra arka planda
  tur kaydı + tercih çıkarımı. Çıkarım yalnız tercih ipucu taşıyan sorularda çalışır (her soruya
  LLM çağrısı eklenmesin). Redis oturumu düşmüş eski sohbete dönüşte son 12 mesaj user_db'den.
- **Uçlar:** kullanıcı `/user-api/chef/{defter,hafiza,sohbetler}`, Chef iç uçları
  `/user-api/internal/users/{id}/chef-*`. KVKK hesap silme ve "tüm hafızayı sil" hepsini temizler.
- Yanıtta `hafiza: {acik, soruldu}`.
- Testler: `tests/test_chef_hafiza.py`.

## 24. Chef bağlamı (Faz 13.5) — 2026-10-09

- **Akşam planı** (`tools/plan_tools.py`, Figma 12): 3 km içindeki menülerden en yüksek puanlı ana
  yemek + tatlı (kategori 11/20/21), mümkünse iki farklı işletmeden. "Çay" durağı yok: kafe
  kategorisi verisi yok, uydurulmuyor.
- **Bağlamsal açılış** `GET /chatbot/acilis` (Figma 07/47): LLM'siz, kurallı — öğün (saat), 2 km
  açık yer ve fırsat sayısı, çipler; `kaynak=kampanya|cekilis|rezervasyon` bildirimden açılış.
  **Hava durumu yok** (veri kaynağı yok; uydurulmuyor).
- **"Tadım'a sor"** (Figma 48): `PromptRequest.isletme_id` → geçmişin başına KAPSAM sistem mesajı.
- Fotoğrafla sor / paylaş / yemek karşılaştırma / şehir-ilçe: mobil (mevcut YOLO ve araçlar).
- Grup oylaması (Faz 13.7): `propose_group_decision` → `karar_taslak`; mobil mevcut "Karar kur"
  ekranını adaylar dolu açar (arkadaş seçimi orada). Başlık ≤ 60 (KararCreate).
- Testler: `tests/test_chef_baglam.py`, `test_chef_eylem.py::test_grup_oylama_taslagi`.

## 25. İşletme Chef'i + #28 haftalık aksiyon kartı (Faz 13.6) — 2026-10-09

- **Yetki iki katman:** işletme araçları (`tools/isletme_tools.py`) yalnız rol=business iken
  bağlanır (`graph._rol_kumesi`; kullanıcıya hiç gösterilmez) ve her araç rolü yeniden kontrol
  eder. İşletme kimliği = JWT sub; model başka işletme isteyemez (parametre yok). Rol
  `kimlik.rol()` (contextvar, JWT'den).
- **Business iç ucu** `/internal/businesses/{id}/chef-ozet`: bu hafta vs geçen hafta, 4 haftalık
  etiket trendi, en çok ARTAN şikâyet + örnek yorum, 1 km rakipler, **#28 aksiyonları**.
- **#28 kararı: aksiyonlar KURAL tabanlı, LLM değil** — işletmeye uydurma tavsiye verilmesin; her
  öneri bir sayıyla gerekçeli (cevapsız yorum ≥3, şikâyet son hafta ≥2× önceki ortalama, puan
  −0,3, rakip +0,3 önde, iki haftadır yorum yok), en fazla 3, önem sırasıyla. Chef bunları cümleye
  çevirir.
- Kampanya da taslak (`kampanya_taslak`); yayın mobilde `POST /business-api/campaigns`.
- Testler: `tests/test_isletme_chef.py`.

## 26. Gastro-pasaport (#31) · bütçe modu (#33) — 2026-10-09

Kullanıcı seçimi (3 seçenekten): **#31 damga defteri**, **#33 Keşfet'te anahtar**.
- #31: `GET /menu-api/menu/me/pasaport` (22 kategori damgası; puan ya da yorum = denendi) +
  `GET /business-api/businesses/me/vizeler` (ilçe vizeleri, ilin toplam ilçesi, sıradaki öneri).
  Veri iki DB'de; mobil iki ucu ayrı çağırır (cross-DB join yok).
- #33: `butce_modu` tablosu (user_db, ayrı tablo: users PATCH akışına karışmasın),
  `GET/PUT /user-api/users/me/butce`; açıkken `chef-baglam.butce` → Chef'e "≤ X TL, max_price=X".
- Testler: `tests/test_gastro_pasaport.py`, `test_chef_hafiza.py::test_butce_modu`.

