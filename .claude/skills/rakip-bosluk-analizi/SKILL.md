---
name: rakip-bosluk-analizi
description: Lezzet Kapısı v2 için rakip değerlendirme platformlarını (Yelp, Google Maps, TripAdvisor, Zomato, Yemeksepeti, Foursquare/Swarm, Beli, HappyCow) tarayıp bizde olmayanı boşluk olarak adlandırma, üç kapı ölçütüyle eleme ve kalanı mikroservis tasarımına çevirme protokolü. "Rakiplerde ne var", "bizde ne eksik", "özellik önerisi çıkar", "yaratıcı fikir", "yol haritası", "önceliklendir", "RAKIP_ANALIZI güncelle", "durum panosu", "yeni madde ekle" gibi her istekte MUTLAKA bu skill'i kullan. Tek karar dosyasının (RAKIP_ANALIZI.md) iç tutarlılığı burada denetlenir.
---

# Rakip Boşluk Analizi

Bu skill bir fikir üretme egzersizi değil, bir **eleme** protokolü. Zor olan fikir bulmak değil;
hangisinin bu mimariye oturduğunu, hangisinin ürünün kimliğini bozduğunu ayırmak.

---

## 0. Önce tek dosyayı oku (atlanmaz)

| Dosya | Rolü | Nerede |
|-------|------|--------|
| `RAKIP_ANALIZI.md` | **Merkez pano** — §2 durum panosu, §3 faz haritası, §4 rakip matrisi, §5 yapılmayacaklar | `../LezzetKapisiv2Hafiza/` |
| `faz0.md`–`faz4.md` | **Madde ayrıntıları** (`#1`–`#45`, `#F1`–`#F6`): ne, neden, nasıl, bitti sayılma ölçütü | `../LezzetKapisiv2Hafiza/` |

> **2026-08-21:** eski üç dosya (`KESINLIKLE_EKLENECEKLER.md`, `YAPILABILECEKLER.md`,
> masaüstündeki `RAKIP_ANALIZI.md`) birleştirilip silindi. Artık tek dosya var; eski kimlikler
> (M1–M6, G-numaraları, A/B/C/D) o dosyada "eski ad" olarak korunuyor.

Aklına gelen fikrin büyük ihtimalle zaten bir numarası var. Yeniden anlatma —
**numarasıyla referans ver** (`zaten Faz 1: #5`, `Faz 3'te bekliyor: #24`).

---

## 1. Rakip taraması

Karşılaştırılan platformlar ve neye bakılacağı:

| Platform | Bizim için ilginç tarafı |
|----------|--------------------------|
| **Yelp** | Yorum ekosistemi, faydalılık oyları, koleksiyonlar, işletme paneli, LLM asistanı, menü görselleştirme |
| **Google Maps** | Konum/harita, popüler saatler, Q&A, yerel rehber seviyeleri, yorumlardan damıtılmış ipuçları |
| **TripAdvisor** | Sıralama şeffaflığı, doğrulama, seyahat bağlamı |
| **Zomato** | Yemek bazlı içerik, ikili puanlama (mekân/paket), menü zenginliği |
| **Yemeksepeti** | Türkiye bağlamı, sipariş sonrası puanlama, kampanya |
| **Foursquare / Swarm** | Check-in, konum doğrulama, oyunlaştırma |
| **Beli** | Sıralamalı liste (rank-based), sosyal takip |
| **HappyCow** | Niş filtre (diyet), topluluk |

Kurallar:
- **Bir özelliği "var" diye yazacaksan kaynağını da yaz.** Rakip ürünler hızlı değişiyor;
  ezberden yazılan matris altı ay sonra yanlış.
- Tarama **özellik** düzeyinde yapılır, ekran düzeyinde değil.
- Bizim sütunumuz dürüst doldurulur: "kısmen" gerçek bir değerdir.

---

## 2. Boşluğu adlandır (madde numarası)

Her boşluk `#<n>` ile numaralanır ve numara **kalıcıdır** — ajanlar ve diğer skill'ler bu
numaralara atıf yapıyor. Var olan numarayı yeniden kullanma; yeni boşluk **sondan devam eder**
(şu an son numara `#45`, yani yeni madde `#46`). Numarayı verdikten sonra maddeyi
**hangi faza** girdiğine karar ver: `RAKIP_ANALIZI.md` §2 durum panosuna satırını ekle **ve**
ilgili `fazN.md` dosyasına maddenin kendi bölümünü (ne · neden · tasarım · bitti sayılma ölçütü) yaz.

Her boşluk için üç satır:

- **Ne eksik** — tek cümle, kullanıcı gözünden.
- **Kimde var, nasıl** — hangi platform, hangi biçimde.
- **Bizde neden yok** — teknik mi, bilinçli karar mı, sadece yapılmadı mı?

---

## 3. Üç kapı ölçütü ile ele

Bir boşluk "kesinlikle eklenecek" olabilmek için **üçünü birden** geçmeli:

1. **Görünürlük** — yokluğunu kullanıcı ya da jüri fark eder mi?
2. **Oturma** — mevcut mimarinin üstüne oturuyor mu? Yeni servis/model gerektiriyorsa 🔴.
3. **Kimlik** — bir *değerlendirme platformu* olmanın gereği mi, süs mü?

Geçemeyen **atılmaz, etiketlenir**: `fikir havuzu` · `gelecek çalışma` · `kapsam dışı`.
Eleme gerekçesi de bir çıktıdır — "neden yapmadık" jüri sorusunun hazır cevabıdır.

**Kapsam dışı olduğu zaten kararlaştırılmış olanlar** (yeniden tartışmaya açma):
sipariş/ödeme · rezervasyon/masa · sadakat programı · ML tabanlı sahte yorum tespiti ·
editoryal içerik · Kafka'ya geçiş · GraphQL · Istio · transactional outbox · çok dillilik.

---

## 4. Kalanı mikroservis tasarımına çevir

Bu adım olmadan liste bir dilek listesidir. Her madde şu dörtlüye indirilir:

| Soru | Nasıl cevaplanır |
|------|------------------|
| **Hangi servis?** | auth · user · business · menu · media · nlp · yolo · chatbot · yeni worker |
| **Hangi DB, neden orada?** | *Veri, birlikte okunduğu yerde durur.* Yorumla birlikte okunan (oy, cevap, bildirim) → `business_db`/`menu_db`. Kullanıcıyla birlikte okunan (favori, tercih, rozet) → `user_db`. Kimlik/oturum → `auth_db`. |
| **Senkron mu, `stream:*` + worker mı?** | Kullanıcının beklediği iş senkron; ağır/tekrarlı hesap event-driven. **Cronjob/polling yok.** Yeni stream gerekiyorsa adını ve consumer group'unu yaz. |
| **Cache / gateway / sınır etkisi?** | Hangi anahtar invalidate olur; gateway'e location gerekir mi; internal uç mu; cross-DB sınırı nasıl aşılıyor. |

**Cross-DB varsayılanı:** mobil iki ucu ayrı çağırıp birleştirir. `internal/` HTTP çağrısı
bağımlılık yaratır (`curated`'da yarattı: Business düşerse Menu'nün `curated`'ı da düşer) —
bilerek seç ve gerekçesini yaz.

**Efor/etki işaretleri:** 🟢 yarım gün · 🟡 1–2 gün · 🔴 3+ gün · ⭐ jüri etkisi yüksek.

---

## 5. Ön koşul kuralı

Hiçbir öneri kritik yolun önüne geçmez:

```
#F1 (compose) → #F2 (dbmate) → #F3 (chatbot mobil) → #F4 (log) → #F5 (doküman) → #F6 (GKE)
```

> **Dağıtılamayan bir projeye özellik eklemek, özellik eklemek değildir.**

Kullanıcı yine de bir özellik istiyorsa yap — ama bu notu bir cümleyle hatırlat.

---

## 6. Yaratıcı fikir üretirken

Özgün fikir "rakipte olmayan" değil, **bizim elimizdeki parçalarla ucuz olan** demektir.
Elde olanlar: PostGIS `location` · BERT `labels[8]` · fiyat/performans ekseni ·
menü öğesi düzeyinde puan · YOLO · Whisper (`/chatbot/transcribe`) · Redis Streams + worker deseni ·
Media/GCS · `created_at` üzerinden hazır zaman serisi.

Bir fikir bunlardan **ikisini birleştiriyorsa** genelde hem ucuz hem özgündür.
Yeni bir model ya da yeni bir servis gerektiriyorsa 🔴 işaretini dürüst kullan.

---

## 7. Çıktı biçimi

Numaralandırma **kesintisiz** (1, 2, 3, 4 …) — kullanıcı numarayla seçiyor.
Her madde:

```
N. Başlık   🟢/🟡/🔴   ⭐
Ne:        tek cümle, kullanıcı gözünden
Rakipte:   hangi platformda nasıl duruyor
Durum:     YENİ | zaten var: #5 (Faz 1) | bekliyor: #24 (Faz 2)
Tasarım:   servis · DB (neden orada) · senkron/stream · cache-gateway-sınır
Efor:      işaret + varsa mimari itiraz
Devir:     seçilirse hangi ajan/skill devralır
```

Dosyanın sonunda bir **seçim rehberi**: "sadece 3 tane yapacaksan", "en ucuz",
"jüriye en çok konuşturan", "kritik yolu geciktirmeyen".

---

## 8. Bitirme kontrolü

- [ ] `RAKIP_ANALIZI.md` okundu; çakışan maddeler numarasıyla etiketlendi, yeniden anlatılmadı.
- [ ] Madde numaraları korundu; yeni boşluklar #46'dan devam etti.
- [ ] Her madde dört soruya (servis/DB/senkronluk/sınır) cevap veriyor.
- [ ] Efor ve jüri etkisi işaretleri var.
- [ ] Elenen fikirler **gerekçesiyle** yazıldı.
- [ ] Kritik yol uyarısı dosyanın başında.
- [ ] Bir madde uygulandıysa `hafiza-senkron` ile durum panosu güncellendi.

---

## Sık yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Rakipte olan her şeyi öneri sanmak | Sipariş/rezervasyon önerilir, ürünün kimliği bozulur |
| Fikri DB kararına indirmemek | "Favori ekleyelim" denir, hangi DB sorusu sonradan pahalıya patlar |
| Zaten planlı maddeyi yeniden anlatmak | Aynı iş iki numarayla iki yerde durur |
| Madde numarasını yeniden kullanmak | Ajanların ve skill'lerin atıfları yanlış maddeye gider |
| Yeni servis gerektiren fikri 🟢 göstermek | Takvim kayar |
| Kaynaksız rakip iddiası | Matris altı ay sonra yanlış, savunulamaz |
| Elenen fikri sessizce silmek | "Neden yapmadınız?" sorusuna cevap kalmaz |
| Numaralandırmayı bölmek | Kullanıcı "3'ü yapalım" diyemez |
