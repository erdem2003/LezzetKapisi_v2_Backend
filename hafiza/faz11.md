# Faz 11 — Masa Rezervasyonu

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz10.md`
>
> Kullanıcı: işletme izin verirse kullanıcılar uygulama üzerinden uygun saatlerde rezervasyon
> yapabilsin. `RAKIP_ANALIZI §5`'teki "rezervasyon kapsam dışı" kararı bu istekle kaldırıldı;
> **ödeme/kapora hâlâ kapsam dışı**.
>
> **Durum:** #83–#87 ✅ (backend + mobil). **Son güncelleme:** 2026-09-26

---

## Kullanıcı kararları (2026-09-26)

| Konu | Karar |
|------|-------|
| Birim | **Masaya.** Kullanıcı kişi + saat seçer, sistem uygun masayı atar; isterse başka masa seçer, salonda görür |
| Onay | **İşletme ayarı:** otomatik ya da elle (elle onayı sahip veya `rezervasyon` yetkili çalışan verir) |
| İptal / gelmeme | İşletmenin belirlediği ücretsiz iptal süresi + gelmeme kaydı; 90 günde 3 gelmeme → o işletmede 30 gün rezervasyon yok |
| Yer | **business-service genişletmesi**, yeni servis değil (#51 çekilişle aynı gerekçe: masa kilidi ve çakışma aynı veritabanında) |
| Ekranlar | Dördünde de **B (bilgi yoğun)** |

## Mimari kararlar

- **Çift rezervasyonu veritabanı engeller:** `EXCLUDE USING gist (masa_id WITH =, zaman WITH &&)
  WHERE durum IN ('bekliyor','onayli','geldi')` (`btree_gist`). Aynı anda gelen iki istekten
  ikincisi `exclusion_violation` → 409. Uygulamadaki kontrol yalnız doğru mesaj ve öneri için.
- **Uygunluk saf fonksiyon:** `rezervasyon_repo.slotlar()`. Girdiler: açılış saatleri, ayar, masalar ve dolu aralıklar.
  Açılış saatleri Pazartesi=1 anahtarlıdır; gece yarısını geçen aralık desteklenir.
  Çıktı her slot için boş masa sayısı ve önerilen masadır. Öneri, en az boş koltuk bırakan masadır; manzara istenirse manzaralılar önce gelir.
- **Doluluğa etki, yazmadan:** onaylı rezervasyonun masası başlangıçtan 30 dk önce ile 15 dk sonrası arasında
  salonda "rezerve" görünür (`durum()` okumada hesaplar). "Geldi" → mevcut `masa_durum(dolu)`,
  yani olay kaydı, kalma süresi ve oran aynı akıştan işler.
- **Zamanlayıcı (cronjob yok):** `rezervasyon:zamanlayici` ZSET'i. Mevcut cekilis-worker ikinci bir tur olarak okur.
  Render'da bu worker business sürecine gömülü çalışır. İki iş var:
  - başlangıçtan 2 saat önce hatırlatma push'u;
  - başlangıca kadar onaylanmamış istek → `suresi_doldu` ve kullanıcıya bildirim.
- **Kişisel veri:** telefon toplanmaz. Ad, rezervasyon anında anlık görüntü olarak saklanır; mobil bunu profil adından doldurur.
  KVKK silmesi kişinin rezervasyonlarını siler. Aynı düzeltmeyle Faz 10'dan kalan eksik de kapandı: doluluk abonelikleri de artık siliniyor.
- **Kötüye kullanım sınırları:**
  - bir işletmede aynı anda en fazla 3 aktif rezervasyon;
  - gelmeme engeli;
  - "geldi" en erken başlangıçtan 1 saat önce, "gelmedi" ancak başlangıçtan sonra işaretlenebilir.

## Maddeler

| # | Madde | Durum |
|---|-------|-------|
| **#83** | Veri modeli + EXCLUDE kısıtı + `rezervasyon` yetkisi | ✅ |
| **#84** | Uygun saatler (herkese açık) + oluşturma + kullanıcı iptali | ✅ |
| **#85** | İşletme: ayarlar, liste, onayla/reddet/geldi/gelmedi, masa değiştir | ✅ |
| **#86** | Zamanlayıcı (hatırlatma, süresi dolan istek) + push olayları | ✅ |
| **#87** | Mobil: rezervasyon yap · rezervasyonlarım · ayarlar · panel sekmesi (Figma B) | ✅ |

## Uçlar (`/business-api`)

- **Herkese açık:** `GET /businesses/{id}/rezervasyon/uygun?tarih=&kisi=[&manzara=][&saat=]`
- **Kullanıcı:** `POST /businesses/{id}/rezervasyon` · `GET /rezervasyonlarim` · `DELETE /rezervasyonlarim/{id}`
- **İşletme (yetki `rezervasyon`):** `GET /rezervasyon/ayar` · `PUT /rezervasyon/ayar` (yalnız sahip) · `GET /rezervasyonlar?gun=` ·
  `POST /rezervasyonlar/{id}/{onayla|reddet|geldi|gelmedi}` · `PATCH /rezervasyonlar/{id}` (masa)
- **İç:** `POST /internal/rezervasyon/zamanlayici?uye=` (cekilis-worker)
- **Push:** `push.rez_yeni` · `push.rez_iptal` (işletmeye), `push.rez_karar` · `push.rez_hatirlatma` (kullanıcıya)

Migration: `services/business/migrations/20260926150000_rezervasyon.sql`.

## Mobil (Figma `xy3LkScXtPdiy2ChxXIbcA`, y=12500)

| Ekran | Figma (B) | Dosya |
|-------|-----------|-------|
| Rezervasyon yap | 295:62 · boş 295:508 | `ui/rezervasyon/RezervasyonYapScreen.kt` |
| Rezervasyonlarım | 298:48 · boş 298:160 | `ui/rezervasyon/RezervasyonlarimScreen.kt` |
| İşletme ayarları | 300:45 · kapalı 300:173 | `ui/rezervasyon/RezAyarScreen.kt` |
| Panel · Rezervasyon sekmesi | 301:75 · boş 301:254 | `ui/rezervasyon/RezPanelSekmesi.kt` |

Giriş noktaları:
- işletme sayfasında "Rezervasyon yap" kartı (yalnız rezervasyon açıksa ve kullanıcı rolüyle);
- profilde "Rezervasyonlarım" (kullanıcı) ve "Rezervasyon" (işletme);
- panelde 4. alt sekme;
- bildirime dokununca ilgili ekran.

**Figma'dan bilinçli sapmalar:**
- **Sekme çubuğu:** panelin rezervasyon sekmesi, mevcut panelle tutarlı olsun diye altta. Çerçevede sekmeler üstteydi.
- **Gün şeridi noktaları:** "doluluk tahmini" yerine o günün **boş yer oranını** gösteriyor. Tahmin verisi yok; gerçek veriyi göstermek yanıltmıyor.

## Doğrulama

- `tests/test_rezervasyon.py` (14 test): açılış aralığı ve gece yarısı · slot sığması ve masa önerisi ·
  ayar ön koşulları ve yetki · otomatik/elle onay · **eşzamanlı iki istekte biri 409** · aktif sınır ·
  iptal süresi · gelmeme engeli · salonda "rezerve" ve "geldi" → masa dolu · masa silme koruması ·
  zamanlayıcı (süresi doldu + hatırlatma) · KVKK silmesi.
- Mobil `assembleDebug`: BUILD SUCCESSFUL ve 0 hata.
- **Emülatör (yerel yığın, kullanıcı tarafı):**
  - işletme sayfasında "Rezervasyon yap" kartı (elle onay metniyle) görünüyor;
  - kişi değişince uygun masa sayısı ve öneri değişiyor (4 kişide en küçük uygun masa Z2);
  - "Başka masa" listesi ve "Salonda göster" (izometrik salon, seçili masa vurgulu) çalışıyor;
  - not yazılıp istek gönderiliyor → Rezervasyonlarım: koyu kart, "2 gün sonra", "onay bekliyor", deniz manzaralı.
- **Emülatörde denenemeyenler (işletme tarafı):** ayarlar ekranı ve panelin rezervasyon sekmesi.
  Host belleği yetmediği için emülatör uygulamayı açılışta ANR ile kapattı. Bu uçlar pytest'te geçiyor, ekranlar derleniyor,
  ama gözle doğrulanmadı.
