---
name: figma-ui-workflow
description: Bir EKRAN ya da önyüz tasarımı gerektiğinde Figma MCP ile (gerekirse Community/Weave görsel-3D araştırmasıyla) 3 gerçek tasarım alternatifi üretip, aynısını masaüstünde HTML önizlemeyle yansıtıp, kullanıcının seçtiğini Jetpack Compose'a uygulama akışı. Kullanıcı "şu ekranı tasarla/yap/oluştur", "profil ekranına özellik ekle", "yeni bir sekme", "bu ekranı yenile", "mobil ui'yi beğenmedim", "şöyle bir sayfa istiyorum" dediğinde ya da bir özellik kullanıcıya GÖRÜNEN yeni bir yüzey getiriyorsa MUTLAKA bu skill'i kullan — kullanıcının skill adı söylemesini BEKLEME. Backend-only işlerde (uç, migration, worker) KULLANMA. Küçük bir bileşen rötuşu için Figma'ya gitmek gereksiz sürtünme: o durumda ekran-tasarim-3-secenek yeterli. 3 seçenek kuralı (rule.md KURAL 1) bu skill içinde uygulanır, ayrıca çalıştırılmaz.
---

# Figma UI Akışı

```
UI GEREKSİNİMİ → tasarim-studyosu (profil + 3 yön + Figma + QA) → SEÇİM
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

**Proje dosyası (tasarımlar buraya gider):** **Lk_V2** · `fileKey` `xy3LkScXtPdiy2ChxXIbcA`
— beyaz tema ekranları `Authentication & Onboarding` sayfasında (392:2). Sayfa listesi,
bileşen kimlikleri ve yerleşim kuralı: **`hafiza/tasarim-profili.md`** (tek kaynak; burada
kopyası tutulmaz). Eski dosya `4Xgb6kXcquwIrhgyHZtjUB` yalnız arşiv.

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

## Adım 3–5.5 — Tasarımı üret: `tasarim-studyosu` skill'ine devret

Tasarım sistemi, malzeme/3D araştırması, üç alternatif ve masaüstü HTML aynası artık
**`tasarim-studyosu`** skill'inin işidir (global kurulu; 2026-10-07). Bu adımda onu yükle
ve Adım 2'de yazdığın gereksinimi brief olarak ver. O skill:

- profili okur: **`hafiza/tasarim-profili.md`** (beyaz tema, Plus Jakarta Sans, Tadım,
  token dosyaları, ölçülmüş kontrast tuzakları, reddedilenler),
- üç alternatifi yön kataloğundan **gerçekten farklı** yönlere atar (eski A sade / B yoğun /
  C alternatif düzen ayrımının yerine) ve Lk_V2'de yan yana panolar olarak çizer,
- animasyonlu ya da 3D alternatifte masaüstü HTML önizlemesini ve render'ı üretir,
- kanıta dayalı QA yapar (kontrast ölçümü, ekran görüntüsü, ≤ 2 düzeltme turu).

Bu skill'de kalan kurallar (devredilen skill bunları değiştiremez):
- Dört durum (yükleniyor · boş · hata · dolu) her alternatifte gösterilir.
- Var olan Compose bileşenine bakmadan yenisi çizilmez (`ui/auth/AuthTasarim.kt`,
  `ui/isletme/IsletmeBilesenleri.kt`, `ui/component/`).
- Weave / `generate_image` gibi kredi harcayan araçlar onaysız çalıştırılmaz.
- Dış Community dosyası birebir kopyalanmaz; yalnız malzeme/desen.

Eski token tablosu (Emerald `#0F6E56`, Material 3 varsayılanları) **geçersizdir** —
beyaz temaya geçildi (2026-10-03).

---

## Adım 6 — Kullanıcı seçimi (ZORUNLU DURAK)

Üçünü **kısa** sun ve **dur**:

```
Yön 01 · <ad>: <tez, tek cümle>
Yön 02 · <ad>: <tez>
Yön 03 · <ad>: <tez>
Önerim: <hangisi, neden — tek cümle>
Figma: <bağlantı>
Masaüstü önizleme: <ekran-adi>-secenekler.html
```

Kullanıcı seçene kadar **Compose kodu yazma.** Bu, bu projedeki tek istisnasız duraklamadır
(`rule.md` KURAL 1).

Seçimden sonra o çerçeve **tek doğruluk kaynağıdır**.

---

## Adım 7 — Seçilen tasarımı çöz

`get_design_context` çağırmadan **önce** `/figma-design-to-code` skill'ini yükle (MCP'nin
kendi zorunlu kuralı — atlanırsa üretilen kod bizim bileşen/token kurallarımızı yok sayar).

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

- Var olan bileşen kullanılabiliyorsa **yenisini yapma** (`AuthTasarim.kt`, `IsletmeBilesenleri.kt`, `ui/component/` içinde `grep`)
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
- Profil ekranı yenilemesi — 3 Figma alternatifi hazır (Yön 01/02/03), KULLANICI SEÇİMİ BEKLENİYOR.
  Figma: <bağlantı> · Seçim sonrası: mobil-compose
```

Seçim yapılınca satırı sil, iş bitince `hafiza-senkron` ile sonucu yaz. Bir bekleme durumu
için kalıcı kayıt tutmak, hafıza dosyalarını gereksiz şişirir.

---

## Bağlam ekonomisi

| Kural | Gerekçe |
|---|---|
| Tasarım sistemi için **`hafiza/tasarim-profili.md`** | Tek kaynak; `AuthTasarim.kt` her seferinde okunmaz |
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
| Üç alternatifin aslında aynı olması | Kullanıcı "hepsi aynı" der | tasarim-studyosu yön kataloğu: her alternatife farklı yön |
| Boş durumu tasarlamamak | İlk kullanıcı boş ekran görür | Adım 2'de dört durumu da yaz |
| Auto Layout yerine elle konumlandırma | Çerçeve düzenlenemez, Compose'a çevrilmez | Dikey yığın + iç boşluk |
| Tasarımı "iyileştirerek" uygulamak | Seçilen şey teslim edilmemiş olur | Çerçeve tek doğruluk kaynağı |
| Var olan bileşeni yeniden yazmak | İki `SeksiyonKarti` | Adım 8'deki dosyalarda `grep` |
| `createAutoLayout` beyaz dolgu getirir | Renkli kartın içinde beyaz dikdörtgen | Yerleşim kapsayıcılarında `f.fills = []` |
| Inter'de emoji glifi yok | 🍽️ yerine kutu görünür | İkon yerine renkli kare/rozet kullan |
| HTML aynası Figma'dan sapıyor | Kullanıcı iki dosyada farklı şey görür | `get_design_context` çıktısını birebir kullan, tahmin etme |
| Weave aracı onaysız çalıştırılıyor | Kredi habersiz harcanır | Adım 3–5.5 — araç adı + maliyetle önce sor |
| Dış Community dosyası birebir kopyalanıyor | Telif/özgünlük riski, bizim tasarım sistemimize oturmaz | Adım 3–5.5 — yalnız malzeme/desen, kendi tokenlarımızla yeniden inşa et |
| İndirilen varlığın kaynağı unutuluyor | Hangi Figma dosyasından geldiği kaybolur | Kaynak dosya adı + link'i teslim notuna yaz |
