---
name: hafiza-senkron
description: Bir iş bittikten sonra Lezzet Kapısı v2'nin hafıza dosyalarını güncelleme ritüeli (rule.md KURAL 5) — RAKIP_ANALIZI.md durum panosunda maddeyi işaretleme, maddenin kendi bölümüne sonuç notu, veri_modeli.md'ye yeni tablo/sütun, README.md ve CLAUDE.md tutarlılığı. "Dokümanı güncelle", "hafızayı güncelle", "yol haritasını güncelle", "durum panosu", "veri modelini güncelle", "bu kararı kaydet", "iş bitti" dendiğinde ya da mimari/kapsam değiştiren bir iş tamamlandığında MUTLAKA bu skill'i kullan. Bilinen doküman sapmaları da burada takip edilir.
---

# Hafıza Senkronu

`rule.md` **KURAL 5**: mimari veya kapsam değiştiğinde ilgili hafıza dosyası güncellenir;
ilerleme kaydedildikçe `RAKIP_ANALIZI.md` güncellenir.

> **2026-08-21 birleşme + ayrışma:** `current_state.md`, `KESINLIKLE_EKLENECEKLER.md` ve
> `YAPILABILECEKLER.md` **silindi**; içerikleri önce `RAKIP_ANALIZI.md`'de toplandı, sonra
> **üçe ayrıldı**: `RAKIP_ANALIZI.md` (merkez pano) · `DURUM.md` (durum + mimari kararlar) ·
> `faz0.md`–`faz4.md` (madde ayrıntıları). Eski kimlikler (M1–M6, G-numaraları, A/B/C/D kodları)
> faz dosyalarında "eski ad" olarak korundu; yeni numaralar `#1`–`#45` ve `#F1`–`#F6`.

Bu dosyaların değeri kararların kendisinde değil, **gerekçelerinde**. Bir karar yazılırken
"ne yaptık" değil "**neden böyle yaptık**" yazılır — özellikle "şunu bilerek yapmadık" türü kararlar.

---

## 0. Hangi dosya ne zaman?

| Dosya | Konum | Ne zaman dokunulur |
|-------|-------|--------------------|
| `RAKIP_ANALIZI.md` | `../LezzetKapisiv2Hafiza/` | **Her tamamlanan işte.** §2 durum panosu · §4 rakip matrisi · yeni fikir (yeni madde numarası) |
| `fazN.md` | `../LezzetKapisiv2Hafiza/` | **Her tamamlanan işte.** Maddenin kendi bölümüne sonuç notu; faz bitince "Faz bitişi" adımları |
| `DURUM.md` | `../LezzetKapisiv2Hafiza/` | Tamamlanan parça · ölçülen sayı · yeni mimari karar · ortam notu |
| `veri_modeli.md` | `../LezzetKapisiv2Hafiza/` | Yeni tablo/sütun/indeks, tekillik kuralı, alan kararı |
| `README.md` | depo kökü | Uç sayısı, kurulum adımı, mimari şema, ölçüm sayısı değiştiğinde |
| `backend.md` / `mobil.md` / `mimari.md` | `../LezzetKapisiv2Hafiza/` | **Mimari** değiştiğinde (nadiren; bunlar tek doğruluk kaynağı) |
| `CLAUDE.md` | depo kökü | Klasör yapısı ya da zorunlu kural değiştiğinde |

⚠️ **Hafıza dosyaları koddan daha eski olabilir.** Bir dosya kodla çelişiyorsa **kod doğrudur**;
çelişkiyi düzelt ve düzelttiğini söyle.

---

## 1. `RAKIP_ANALIZI.md`'ye ne yazılır

Üç şey, bu sırayla:

1. **Ne tamamlandı** — §2 durum panosunda o satırın durumunu ✅ yap **ve** maddenin **faz
   dosyasındaki** bölümüne bir cümlelik sonuç notu ekle (madde numarasıyla: #F1, #5, #12 gibi).
   Ölçüm yapıldıysa **sayı** (ör. "97 test yeşil", "p95 180 ms") — sayılar ayrıca `DURUM.md` §1'e.
2. **Ne kaldı** — iş yarım bittiyse eksiği açıkça yaz. Bu depoda "yazıldı, commit'lendi,
   hiç çalıştırılmadı" bir kez oldu ve hâlâ açık madde olarak duruyor; o dürüstlük korunur.
3. **Hangi karar verildi ve neden** — özellikle reddedilen alternatif. Örnek üslup:
   *"Transactional outbox analiz edildi, gerekmiyor: yıldız akışı idempotent recompute ile
   kendini onarıyor, mail akışı zaten fail-fast 503. Yerine mutabakat taraması."*

Yazma: yeni bilgi eskisinin üstüne yazılmaz, **eklenir**; tarih düşülür.

---

## 2. `veri_modeli.md`'ye ne yazılır

- Yeni tablo: tüm kolonlar, tipler, `CHECK`, `UNIQUE`, `ON DELETE` davranışı, indeksler.
- Yeni kolon: hangi tabloya, neden, varsayılanı ne.
- **Hangi DB'de olduğu ve neden orada olduğu** — bu tek satır jüri sorusunun cevabı:
  *"Favori `user_db`'de çünkü kullanıcının verisi; oy `business_db`'de çünkü yorumla
  birlikte okunuyor."*

**Not (2026-08-22'de kapatıldı):** `veri_modeli.md` bir dönem istatistik kolonlarını
`businesses`/`menu_items` içinde gösteriyordu; artık `business_stats` / `menu_stats` ayrı
tablolar olarak, ayrılma gerekçesiyle birlikte yazılı.

---

## 3. Durum panosunu işaretleme

İki dosyaya dokunulur:

- **`RAKIP_ANALIZI.md` §2 durum panosu** — maddenin `Durum` sütununu güncelle (⬜ → 🔄 → ✅).
- **`fazN.md` içindeki maddenin kendi bölümü** — tamamlanma tarihi ve varsa sapma notu
  (planlanandan farklı yapıldıysa neden). **Bitti sayılma ölçütü** karşılanmadıysa madde ✅ olmaz.
- **Faz bittiyse** — o faz dosyasının sonundaki **"Faz bitişi"** adımları uygulanır; bunlardan biri
  `ozetler/fazN-ozet.html` üretimidir (içerik şartnamesi: `RAKIP_ANALIZI.md` §6).
- **Numaraları yeniden numaralandırma** — `#1`–`#45` ve `#F1`–`#F6` kalıcıdır; ajanlar ve
  skill'ler onlara atıf yapıyor. Yeni madde **sona eklenir** (#46, #47...).
- Üstteki **"son güncelleme"** tarihini değiştir.

---

## 4. Bilinen doküman sapmaları (takip listesi)

Bu skill her çalıştığında listeye bak; ilgili dosyaya dokunuyorsan sapmayı da kapat.

| Sapma | Gerçek |
|-------|--------|
| `CLAUDE.md` ortak kodu `libs/` diyor | Gerçek klasör **`shared/`** |
| `CLAUDE.md`/`backend.md` `notification` servisi listeliyor | Böyle bir servis **yok**; işi Mail Worker yapıyor |
| `README.md` `router → deps → service → repository` diyor | **`service/` katmanı yok**; router doğrudan repository çağırıyor |
| `backend.md` / `mobil.md` 25 Temmuz tarihli | Chatbot, C1–F1 ve gateway çalışmalarından **önce**; `RAKIP_ANALIZI.md` daha güncel |

Sapmayı kapattıysan bu tablodan da sil.

---

## 5. Bitirme kontrolü

- [ ] `RAKIP_ANALIZI.md` §2 durum panosunda maddenin durumu güncellendi.
- [ ] Maddenin **faz dosyasındaki** bölümüne sonuç notu yazıldı: ne bitti · ne kaldı · hangi karar, neden.
- [ ] Yeni mimari karar ya da ölçülen sayı varsa `DURUM.md`'ye işlendi.
- [ ] Faz bittiyse o faz dosyasının "Faz bitişi" adımları uygulandı (özet HTML dâhil).
- [ ] Üstteki "son güncelleme" tarihi değiştirildi.
- [ ] Ölçüm yapıldıysa **sayı** yazıldı (tahmin değil).
- [ ] Yeni tablo/sütun varsa `veri_modeli.md`'ye işlendi, DB seçimi gerekçesiyle.
- [ ] Uç/kurulum/şema değiştiyse `README.md` uyumlu.
- [ ] Dokunulan dosyadaki bilinen sapma varsa kapatıldı (ve §4 tablosundan silindi).
- [ ] Hiçbir dosyaya **sır** yazılmadı (anahtar adı geçebilir, değeri geçemez).

---

## Sık yapılan hatalar

| Hata | Sonuç |
|------|-------|
| Sadece "yapıldı" yazmak | Altı ay sonra neden öyle yapıldığı bilinmez |
| Reddedilen alternatifi yazmamak | Jüri "şunu neden kullanmadınız" diye sorar, cevap yok |
| Yarım işi tam göstermek | "Yazıldı ama hiç çalıştırılmadı" gizlenir, sonra pahalıya patlar |
| Eski bilgiyi silip üstüne yazmak | İlerlemenin izi kaybolur |
| Kodla çelişen dosyayı doğru kabul etmek | Yanlış şemaya göre kod yazılır |
| G/M numaralarını yeniden numaralandırmak | Dosyalar arası atıflar yanlış maddeye gider |
| Mobil değişikliğini yalnız backend dosyasına yazmak | İki depo arasındaki durum kopar |
