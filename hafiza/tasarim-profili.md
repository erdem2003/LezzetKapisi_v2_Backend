# Tasarım profili — Lezzet Kapısı

> `tasarim-studyosu` skill'i her tasarım işinde önce bu dosyayı okur. Buradaki kararlar
> kullanıcı kararıdır; skill kendi zevkiyle ezmez. Bir karar değişirse tarih + nedenle
> güncellenir. Ayrıntılı geçmiş: Claude hafızasındaki `maskot-tadim` ve
> `sekerci-tasarim-dili-secildi` notları.

## Kimlik
- Ürün: işletmeleri ve yemekleri yıldız (0–5), yorum ve fiyat/performans (0–10) ile
  değerlendirme; keşif, rezervasyon, çekiliş/kampanya, grup kararı, yapay zekâ sohbet.
- Platform: Android (Jetpack Compose, Material 3). Web istemcisi yok.
- Marka sesi: sıcak, samimi, abartısız; ünlem yağmuru yok.
- İmza öğesi: **kapak açılınca altından sızan sıcak ışık** ("Lezzet Kapısı").

## Değişmez kararlar
| Karar | Değer | Tarih | Neden |
|---|---|---|---|
| Tema | **Beyaz tema**; krem/Şekerci teması bırakıldı | 2026-10-03 | Kullanıcı iki temayı karşılaştırıp seçti |
| Zemin / yüzey | `#FFFFFF` / `#FAF7F3` | 2026-10-03 | |
| Mürekkep | `#1F1A17` · `#6B625B` · `#A39A92` (yalnız dekoratif/placeholder — bkz. tuzaklar) | 2026-10-03 | |
| Çizgi | `#ECE6DF`, 1 dp | 2026-10-03 | |
| Marka rengi | domates `#FF5A36` (tek vurgu); koyu `#E0461F`; açık `#FFF0EB` | 2026-10-03 | |
| Destek renkleri | tereyağı `#FFD166`, nane `#2EC4B6` (maskot ve vurgu detayı) | 2026-10-02 | Tadım paleti |
| Font | **Plus Jakarta Sans** (ExtraBold başlık, Bold, SemiBold, Medium, Regular) | 2026-10-03 | |
| Başlık harf aralığı | −2 %; gövde satır yüksekliği %150 | 2026-10-03 | `AuthYazi` |
| Şekil | kart r16, 1 dp çizgi, yumuşak gölge | 2026-10-03 | |
| Alt menü | 5 sekme (kullanıcı); işletme: Ana Sayfa, Ara, Chef, Menü, Profil | 2026-10-02 | |
| Maskot | **Tadım** — yüzlü servis kapağı; domates kubbe, tereyağı topuz, nane papyon ve tabak | 2026-10-02 | 5 konsept içinde 24/25 |
| Salon / masa ekranları | **3B izometrik** | 2026-10-03 | Kullanıcı 2B'yi beğenmedi |
| Uygulama ikonu | tereyağı `#FFD166` zemin + Tadım yakın çekim (Page 2 · 355:640) | 2026-10-04 | |

## Reddedilenler (tekrar önerme)
- **Demli** (çay bardağı maskot) ve **10 aday figür** (Simit Sami, Dürüm Dayı, Cezve Efendi,
  Pideci Kayık, Sahan Sultan, Baklava Bey, Ateş Biber, Lokum Leyla, Döner Usta, Kase Kâmil)
  — 2026-10-02 — beğenilmedi.
- **Otomatik reskin** (eski ekranı kopyalayıp renk/font değiştirme) — 2026-10-02 —
  "eski tasarımın aynısı". Yeniden tasarım sıfırdan çizilir.
- **Krem / Şekerci teması** (Fredoka + Nunito, sert gölgeli buton) — 2026-10-03.

## Figma
- Dosya: **Lk_V2** · fileKey `xy3LkScXtPdiy2ChxXIbcA`
- Sayfalar: `Page 1` (0:1, eski ekranlar/içerik kaynağı) · `Page 2` (352:2, Tadım:
  Konseptler 355:2, Karakter 355:423, Pozlar 354:2, Ekranlar 355:983) · `Page 3`
  (352:1068, Foto kütüphanesi 357:2) · `Authentication & Onboarding` (392:2, **beyaz tema
  ekranlarının ana sayfası**) · `akış` (478:2641) · `bildirimler` (536:2) · `page5` (556:2,
  keşif panoları).
- Tadım poz bileşenleri: Merhaba 354:6 · Harika 354:54 · Düşünüyor 354:100 ·
  Hazırlıyor 354:149 · Kutlama 354:199 · Keşif 354:251 · Eyvah 354:305 · Bekliyor 354:353.
  Yeni ekranda maskot **instance** olarak kullanılır, yeniden çizilmez; aynı ekranda iki
  Tadım olmaz.
- Fotoğraflar: Foto kütüphanesi (357:2) imageHash'leri — adana, corba, kumpir, humus,
  ezme, baklava, pilav, kofte, cacik, sis, pide, kuzu.
- Yeni beyaz ekran: 392:2 sayfasında ilgili panonun altına/sağına.
- Eski dosya (yalnız arşiv): "Lezzet Kapısı — Maskot" `JvNCL3lDDvjqGWh178uz1r`; proje
  ekranları dosyası `4Xgb6kXcquwIrhgyHZtjUB` (figma-ui-workflow).

## Kod (mobil repo `LezzetKapisiv2`)
- Token'lar: `ui/auth/AuthTasarim.kt` (`AuthRenk`, `PlusJakartaSans`, `AuthYazi`),
  `ui/isletme/IsletmeBilesenleri.kt` (`IsRenk`). Yeni token buraya eklenir, yeni dosya açılmaz.
- Font dosyaları: `res/font/plus_jakarta_sans_*`.

## Bilinen tuzaklar
- **Kontrast (ölçüldü 2026-10-07):**
  `#A39A92`/beyaz = 2.77:1 ✗ → metinde (sekme etiketi dahil) kullanma; pasif metin için
  `#7A716A` (4.78:1). Beyaz/`#FF5A36` = 3.10:1 → beyaz yazı domates zeminde yalnız
  ≥ 19 px kalın (buton etiketi 16 px ise zemin `#C93D1C`, 5.04:1). Domates küçük metin
  beyaz zeminde ✗ → küçük vurgu metni `#C93D1C`. `#1E9E77` başarı metni ✗ → `#178263`.
- Fredoka "ş"yi ayrık çizer (krem tema bırakıldığı için artık önemsiz).
- Figma'da `figma.skipInvisibleInstanceChildren` açık gelir; gizli instance katmanı için false yap.
- `createImageAsync` yok; görsel yüklemek için `upload_assets`. Windows curl'de `--ssl-no-revoke`.

## Süreç kuralları
- Yeni ekran / görünüm değişikliği: **3 seçenek, kullanıcı seçer** (rule.md KURAL 1),
  **önce göster sonra kodla**. Seçilen Figma çerçevesi Compose için tek doğruluk kaynağı.
- Android'e aktarım `figma-ui-workflow` skill'iyle.
