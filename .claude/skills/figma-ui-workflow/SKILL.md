---
name: figma-ui-workflow
description: Bir EKRAN ya da önyüz tasarımı gerektiğinde Figma MCP ile 3 gerçek tasarım alternatifi üretip, kullanıcının seçtiğini Jetpack Compose'a uygulama akışı. Kullanıcı "şu ekranı tasarla/yap/oluştur", "profil ekranına özellik ekle", "yeni bir sekme", "bu ekranı yenile", "şöyle bir sayfa istiyorum" dediğinde ya da bir özellik kullanıcıya GÖRÜNEN yeni bir yüzey getiriyorsa MUTLAKA bu skill'i kullan — kullanıcının skill adı söylemesini BEKLEME. Backend-only işlerde (uç, migration, worker) KULLANMA. Küçük bir bileşen rötuşu için Figma'ya gitmek gereksiz sürtünme: o durumda ekran-tasarim-3-secenek yeterli. 3 seçenek kuralı (rule.md KURAL 1) bu skill içinde uygulanır, ayrıca çalıştırılmaz.
---

# Figma UI Akışı

```
UI GEREKSİNİMİ → TASARIM SİSTEMİ → 3 FIGMA ALTERNATİFİ → SEÇİM
                                                            ↓
        HAFIZA ← DENETİM ← TEST ← GÖRSEL DOĞRULAMA ← COMPOSE
```

**Seçilen Figma çerçevesi TEK DOĞRULUK KAYNAĞIDIR.** Compose kodu ondan üretilir; tasarım
yeniden yorumlanmaz.

---

## Adım 0 — Bu skill gerçekten gerekli mi?

| Durum | Ne yap |
|---|---|
| Backend-only (uç, migration, worker) | **Bu skill'i kullanma.** `uctan-uca-ozellik` yeter |
| Var olan bir bileşene rozet/satır ekleme | `ekran-tasarim-3-secenek` (ASCII) yeter — Figma'ya gitmek 20 dakika sürtünme |
| **Yeni ekran** ya da bir ekranın **görünümünün değişmesi** | ✅ Bu skill |

Yanlış tarafa düşmenin bedeli asimetrik: gereksiz Figma turu zaman kaybı, atlanmış tasarım
turu **çöpe giden bir günlük Compose kodu**. Bu projede bir kez oldu (bkz. `hafiza/DURUM.md`
§3.1) — kural o yüzden var.

---

## Adım 1 — Figma MCP'yi DOĞRULA (uydurma)

Tasarım üretmeye başlamadan **önce** eriştiğini kanıtla:

```
mcp__figma__whoami          → seat "Full" mu? (Viewer ise write YOK)
mcp__figma__get_metadata    → fileKey ile dosya açılıyor mu?
```

**Proje dosyası (tasarımlar buraya gider):**
- `fileKey`: `4Xgb6kXcquwIrhgyHZtjUB`
- Sayfa: `0:1` (Page 1)
- URL: `https://www.figma.com/design/4Xgb6kXcquwIrhgyHZtjUB/Lezzet-Kapısı`

**Dosyanın düzeni (2026-08-22 sonrası):** `y=0` Faz 3 özellik ekranları ·
`y=1600` kimlik akışı · `y=2900` kullanıcı tarafı · `y=4600` işletme tarafı ·
`y=6100` boş/yükleniyor/hata durumları. Yeni bir ekran eklerken **ilgili satırın sonuna**
(x = son çerçeve + 450) koy; satır etiketleri canvas'ta `ETIKET · …` adlı metinlerdir.

⚠️ **Write yetkisi yoksa ya da MCP bağlı değilse: bunu AÇIKÇA SÖYLE ve
`ekran-tasarim-3-secenek`'e (ASCII) düş.** Yapmış gibi davranma — kullanıcı Figma'yı
açıp boş sayfa gördüğünde kaybedilen şey bir tasarım değil, güven olur.

`use_figma` çağırmadan **önce** `/figma-use` skill'ini yükle (MCP'nin kendi zorunlu kuralı).

---

## Adım 2 — UI gereksinimini çıkar (kod okumadan önce)

Şunları **yazılı** belirle; tasarım bunlar olmadan eksik çıkar:

- **Ekranlar:** hangi yeni yüzey(ler)?
- **Aksiyonlar:** kullanıcı ne yapabilir? (dokun, kaydır, uzun bas, geri)
- **Durumlar — dördü de:** yükleniyor · **boş** · hata · dolu
- **Navigasyon:** nereden gelinir, nereye gidilir, geri ne yapar?

⚠️ **Boş durum en çok atlanan ve en çok görülen ekrandır.** Yeni bir özellikte herkes
başlangıçta boş durumu görür. "Henüz yorum yok" yerine ne yazacağını tasarımda göster.

---

## Adım 3 — Tasarım sistemi (bu bölüm ezberdir, dosya okuma)

Bu değerler `ui/theme/Color.kt` ve `Type.kt`'den çıkarıldı. **Her seferinde okuma** —
buradan kullan; yalnızca değiştiklerinden şüphelenirsen doğrula.

**Renkler**

| Token | Hex | Kullanım |
|---|---|---|
| `Emerald` | `#0F6E56` | Ana renk: birincil buton, vurgu |
| `EmeraldBright` | `#1D9E75` | Parlak vurgu, olumlu durum, doğrulama rozeti |
| `EmeraldContainer` | `#E1F5EE` | Açık kapsayıcı, seçili alan |
| `StarYellow` | `#FBBF24` | Yalnız yıldız/puan |
| `OlumsuzRenk` | `#E24B4A` | Hata, uyarı, bildirme |
| Açık tema | zemin `#FBFDFB` · yüzey `#FFFFFF` · metin `#1A1C1B` · çizgi `#C3C8C4` |
| Koyu tema | zemin `#121513` · yüzey `#1B1B19` · metin `#E3E3DE` · çizgi `#3A3A36` |

**Tipografi** — Material 3 ölçeği: `titleLarge` 22sp · `bodyLarge` 16sp · `bodyMedium` 14sp ·
`labelSmall` 11sp. Kart başlıkları 17sp/SemiBold, ikincil metin 12-13sp.

**Aralık:** 4'ün katları. Ekran kenarı `16dp` · kart içi `14dp` · bölümler arası `10dp` ·
öğeler arası `8dp`.

**Köşe:** kart `16dp` · düğme/kutu `12dp` · rozet `20dp` (hap).

**Var olan bileşenler — yenisini yapmadan önce bunlara bak:**
`SeksiyonKarti` · `SeksiyonBasligi` · `YorumGuvenRozeti` · `GuvenliPuanBasligi` ·
`CheckInKarti` · `AcikKapaliRozeti` · `ZamRozeti` · `YerindeRozeti` ·
`YorumEtkilesimSatiri` · `YorumOzetiKarti` · `IsletmeBilgiKarti` · `IsletmeCevabiKutusu`
(→ `ui/component/FazBilesenleri.kt`, `CheckInKarti.kt`)

Ekran boyutu: **393 × 852** (modern Android referansı).

---

## Adım 4 — Figma Community araştırması (isteğe bağlı, kısa)

Yalnızca **desen fikri** için ve yalnız gerekiyorsa. Kopyalama yok, taklit yok — başka bir
ürünün ekranını çizmek hem özgün değil hem de bizim tasarım sistemimize oturmaz.

Araştırmayı özellik kapsamıyla sınırla; "restoran uygulaması tasarımları" diye genel tarama
yapma. Çoğu ekran için bu adım **atlanır**.

---

## Adım 5 — ÜÇ alternatif üret (gerçek Figma çerçevesi)

Üçü de **aynı sayfada**, yan yana, `0:1` altında. Her biri:

- Gerçek çerçeve (screenshot değil), 393 × 852
- **Auto Layout** (dikey yığın + iç boşluk) — elle konumlandırma değil
- Yukarıdaki renk/tipografi/aralık tokenları
- Compose'a çevrilebilir yapı: satır/sütun/kart hiyerarşisi

Üç yaklaşım **gerçekten farklı** olmalı; aynı tasarımın üç rengi değil:

| | Yaklaşım | Ne zaman kazanır |
|---|---|---|
| **A — Sade** | Az öğe, bol boşluk, tek birincil aksiyon | Odak tek işte; hız önemli |
| **B — Bilgi yoğun** | Kart/rozet/sayaç zengin, çok veri bir ekranda | Kullanıcı karşılaştırma yapıyor |
| **C — Alternatif düzen** | Farklı navigasyon/yerleşim (sekme, alt sayfa, kaydırma) | Akış farklı kurulabiliyorsa |

Her alternatifin **boş durumunu** da göster (ayrı küçük çerçeve ya da not).

---

## Adım 6 — Kullanıcı seçimi (ZORUNLU DURAK)

Üçünü **kısa** sun ve **dur**:

```
A — Sade: <tek cümle>
B — Bilgi yoğun: <tek cümle>
C — Alternatif düzen: <tek cümle>
Figma: <bağlantı>
```

Kullanıcı seçene kadar **Compose kodu yazma.** Bu, bu projedeki tek istisnasız duraklamadır
(`rule.md` KURAL 1).

Seçimden sonra o çerçeve **tek doğruluk kaynağıdır**.

---

## Adım 7 — Seçilen tasarımı çöz

`get_design_context` ile seçilen çerçeveyi oku: düzen, aralık, tipografi, renk, bileşen,
durumlar.

**Tüm sayfayı değil yalnız seçilen çerçeveyi** çek. Diğer iki alternatifin verisi artık
gereksiz ve context'i doldurur.

Tasarımı **yeniden yorumlama.** "Daha iyi olur" diye aralık değiştirmek, kullanıcının
seçtiği şeyi teslim etmemektir.

---

## Adım 8 — Compose uygulaması

`mobil-compose` ajanı + `ekran-dilimi` skill'i (mobil deposunda).

Sıra **içten dışa**: DTO → Api → Repository → ViewModel → Ekran. Ağ katmanı çalışmadan
ekran yazmak, hata ayıklamayı iki katmana yayar.

- Var olan bileşen kullanılabiliyorsa **yenisini yapma** (yukarıdaki listeye bak)
- MVVM sınırı: iş mantığı ViewModel'de, Composable'da değil
- Gereksiz mimari değişiklik yok
- `NavGraph.kt` **yıldızlı import kullanmıyor** — yeni ekranın importunu elle ekle

**Bitti ölçütü:** `gradlew assembleDebug` BUILD SUCCESSFUL **ve** `grep -cE "^e: "` = 0.
Çıkış kodu tek başına yeterli değil — bu depoda bir kez yanılttı.

---

## Adım 9 — Görsel doğrulama

Figma çerçevesiyle uygulanan ekranı karşılaştır: aralık · tipografi · hizalama · renk ·
bileşen boyutu · durumlar (özellikle **boş durum**).

Belirgin fark varsa düzelt. "Yaklaşık aynı" yeterli değil; kullanıcı seçtiği tasarımı
bekliyor.

---

## Adım 10 — Test, denetim, hafıza

1. `python -m pytest -q` (backend dokunulduysa) — sayıyı söyle
2. `kod-denetci` ajanı — mobil mimari, tekrar eden bileşen, gereksiz kod
3. `hafiza-senkron` — karar ve **gerekçesi** (hangi alternatif seçildi ve neden)

---

## Durum takibi (mevcut hafıza yapısında)

Ayrı bir sistem kurma. Tasarım bekleyen bir iş varsa `hafiza/DURUM.md` §3 "Açık kalan
kararlar" altına **tek satır**:

```
- Profil ekranı yenilemesi — 3 Figma alternatifi hazır (A/B/C), KULLANICI SEÇİMİ BEKLENİYOR.
  Figma: <bağlantı> · Seçim sonrası: mobil-compose
```

Seçim yapılınca satırı sil, iş bitince `hafiza-senkron` ile sonucu yaz. Bir bekleme durumu
için kalıcı kayıt tutmak, hafıza dosyalarını gereksiz şişirir.

---

## Bağlam ekonomisi

| Kural | Gerekçe |
|---|---|
| Tasarım sistemi için **bu dosyayı** kullan | Renk/tipografi ezberde; `Color.kt` her seferinde okunmaz |
| Yalnız **seçilen** çerçeveyi çöz | Üç alternatifin tamamını çekmek 3× veri |
| Figma XML'ini ana konuşmaya dökme | Özet + `node-id` yeter |
| Compose tarafında `grep` ile bileşen ara | Tüm `ui/` klasörünü tarama |
| Community araştırmasını atla (çoğu ekranda) | Desen zaten belli |
| Uzun kod bloğu değil `dosya:satır` | Konuşma context'i pahalı |

---

## Sık düşülen tuzaklar

| Tuzak | Belirti | Çare |
|---|---|---|
| Write yetkisi yokken "oluşturdum" demek | Kullanıcı Figma'da boş sayfa görür | Adım 1'de doğrula, yoksa ASCII'ye düş |
| Üç alternatifin aslında aynı olması | Kullanıcı "hepsi aynı" der | Yaklaşım tablosuna sadık kal |
| Boş durumu tasarlamamak | İlk kullanıcı boş ekran görür | Adım 2'de dört durumu da yaz |
| Auto Layout yerine elle konumlandırma | Çerçeve düzenlenemez, Compose'a çevrilmez | Dikey yığın + iç boşluk |
| Tasarımı "iyileştirerek" uygulamak | Seçilen şey teslim edilmemiş olur | Çerçeve tek doğruluk kaynağı |
| Var olan bileşeni yeniden yazmak | İki `SeksiyonKarti` | Adım 3 listesine bak |
| `createAutoLayout` beyaz dolgu getirir | Zümrüt kartın içinde beyaz dikdörtgen | Yerleşim kapsayıcılarında `f.fills = []` |
| Inter'de emoji glifi yok | 🍽️ yerine kutu görünür | İkon yerine renkli kare/rozet kullan |
