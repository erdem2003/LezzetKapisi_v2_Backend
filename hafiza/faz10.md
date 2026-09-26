# Faz 10 — Anlık Doluluk, Çalışan Hesapları, İzometrik Salon

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz9.md`
>
> Kullanıcı, oraya gitmek isteyen biri için işletmenin **şu an ne kadar dolu olduğunu** ve
> **kuyruk olup olmadığını** görmek istedi. Veri kaynağı işletmenin kendisi: işletme çalışan
> hesabı açar, çalışanlar "geldi / çıktı / sipariş / kuyruk" kaydı düşer ve masa durumunu işler.
> Masalar ve koltuklar izometrik 2.5B salon görünümünde çizilir.
>
> **Durum:** **#76–#82 ✅** (backend + mobil, yerelde emülatörde uçtan uca denendi).
> **Son güncelleme:** 2026-09-26

---

## Verilen kararlar

| Konu | Karar | Gerekçe |
|------|-------|---------|
| Görselleştirme | İzometrik 2.5B, Compose Canvas, ek kütüphane yok | Figma'daki JS `scene()` birebir Kotlin'e taşındı; 3B motor gereksiz ağırlık |
| Çalışan kimliği | auth `credentials.role='employee'` + `isletme_id` (self-FK CASCADE) + `sifre_degismeli` | Tek kimlik tablosu; işletme silinince çalışanlar da silinir |
| Hesap açma | İşletme e-posta + geçici şifre verir; ilk girişte şifre değişir | Doğrulama maili yok; JWT'de `sd` claim'i, yalnız `/calisan/ben` ve şifre değiştirme serbest |
| Yetkiler | business_db `calisanlar.yetkiler`: kayit · masa_durum · masa_duzen · rapor | Yetki değişince yeni token gerekmez; 60 sn cache |
| Çalışan silme | Anında etkili: kimlik + refresh token silinir, `aski_isaretle` eldeki access token'ı düşürür | Faz 9 askıya alma altyapısı yeniden kullanıldı |
| Görünürlük | **Her şey herkese açık** (oran, kuyruk, salon, boş masa) | Kullanıcı kararı |
| Oran | Masa varsa Σ dolu_koltuk / Σ koltuk, yoksa iceride / kapasite_elle | Masa düzeni en doğru kaynak |
| Gün sıfırlama | Tembel (İstanbul tarihi değişince), cronjob yok | Proje kuralı: cronjob yok |
| Bayat veri | Son güncelleme > 45 dk → gri + "eski veri", bekleme "—" | Eski sayıyı canlı göstermek yanıltır |
| Bekleme | ceil(bekleyen_grup × medyan kalma / masa sayısı); boş masa kuyruğu emer; veri yoksa 45 dk | Medyan son 7 günün dolu→boş sürelerinden |
| Anlık güncelleme | 10 sn yoklama (`repeatOnLifecycle`), uç 5 sn cache | Render'da WebSocket ayrı adres ister; doluluk için 10 sn yeter |
| Kapsam | Ödeme yok, sipariş içeriği yok, rezervasyon sistemi yok | "Rezerve" yalnız çalışanın koyduğu etiket; "sipariş" yalnız sayaç (RAKIP_ANALIZI §5) |
| Kat/bölüm | `salon_alanlari`: tur (kat/bolum), ortam, manzara, genişlik × derinlik | Çok katlı ve bölümlü işletmeler; manzara temalı zemin/duvar |
| Masa | x, y, genişlik/derinlik 1–4, yön 0/90/180/270, şekil, oturma stili, manzaralı | L/U koltuk, berjer, bank, tabure; çakışma ve sınır kontrolü repoda, alan satırı FOR UPDATE kilitli |
| Keşif | `nearby` her satıra doluluk rozeti; `sakin` ve `manzara` filtreleri | Bilinmeyen doluluk "sakin" sayılmaz |

---

## Maddeler

| # | Madde | Durum |
|---|-------|-------|
| **#76** | Çalışan hesapları: aç / sil / şifre sıfırla / yetki ver; ilk girişte şifre değiştirme | ✅ |
| **#77** | Anlık doluluk: sayaç olayları, geri al (5 dk), kapasite, oran, kuyruk, akıllı bekleme | ✅ |
| **#78** | İzometrik salon: kat/bölüm, manzara temaları, masa/oturma stilleri, sürükle-bırak düzenleyici | ✅ |
| **#79** | Sakinleşince haber ver (abonelik → `stream:push`, 3 saat geçerli, tek bildirim) | ✅ |
| **#80** | Gerçek popüler saatler (`doluluk_saatlik`, ≥ 7 farklı gün sonra `kaynak: "gercek"`) | ✅ |
| **#81** | Keşif rozeti + "şimdi sakin" ve manzara filtreleri (Yakınımdaki, Figma B) | ✅ |
| **#82** | Günlük rapor (giriş/çıkış/sipariş, ortalama kalma, en yoğun saat, çalışan başına kayıt) | ✅ |

---

## Uçlar (gateway: `/business-api`)

- **Çalışanlar (yalnız işletme):** `GET/POST /calisanlar`, `PATCH/DELETE /calisanlar/{id}`, `POST /calisanlar/{id}/sifre`
- **Çalışanın kendisi:** `GET /calisan/ben` (geçici şifreyle de açık)
- **Doluluk (yetki `kayit`):** `POST /doluluk/olay`, `POST /doluluk/geri-al`, `PUT /doluluk/kapasite`
- **Salon:** `GET /salon`; `POST/PATCH/DELETE /salon/alanlar[/{id}]` ve `/salon/masalar[/{id}]` (yetki `masa_duzen`); `PUT /salon/masalar/{id}/durum` (yetki `masa_durum`)
- **Herkese açık:** `GET /businesses/{id}/doluluk` (5 sn cache; girişliyse `abone` alanı), `POST/DELETE /businesses/{id}/doluluk/haber-ver`
- **Rapor (yetki `rapor`):** `GET /doluluk/rapor?gun=`
- **Keşif:** `GET /nearby?...&sakin=true&manzara=deniz` — her satırda `doluluk: {oran, kuyruk, eski_mi, manzaralar}`
- **auth:** `POST /auth/sifre-degistir`; iç uçlar `POST/DELETE /auth/internal/calisan`, `POST /auth/internal/calisan/{id}/sifre`

Migration'lar: auth `20260926100000_calisan_hesaplari.sql` · business `20260926110000_doluluk_salon.sql`
(tablolar: `calisanlar`, `doluluk_anlik`, `salon_alanlari`, `salon_masalar`, `doluluk_olaylari`,
`doluluk_abonelik`, `doluluk_saatlik` — bkz. `veri_modeli.md`).

---

## Mobil (LezzetKapisiv2, `v2-yeni-frontend`)

Figma dosyası `xy3LkScXtPdiy2ChxXIbcA`. Final satır y=9400; keşif rozeti y=10500 (boş durum y=11450).

| Ekran | Figma | Dosya |
|-------|-------|-------|
| Kullanıcı salonu (kat geçişi, masa kartı, haber ver) | `final-salon-kullanici` 278:2 | `ui/salon/SalonKullaniciScreen.kt` |
| İşletme sayfası doluluk kartı | `final-isletme-doluluk-karti` 279:329 | `ui/salon/DolulukKarti.kt` |
| İşletme paneli (Sayaç · Salon · Rapor) | 278:336 · 279:375 · 279:424 | `ui/salon/IsletmePanelScreen.kt` |
| Salon düzenleyici | `final-salon-duzen` 279:2 | `ui/salon/SalonDuzenScreen.kt` |
| Çalışanlar + ekle modalı | 279:490 · 279:567 | `ui/salon/CalisanlarScreen.kt` |
| İlk giriş şifre değiştirme | 279:599 | `ui/salon/SifreDegistirScreen.kt` |
| Yakınımdaki rozet + filtreler (**B seçildi**) | `doluluk-kesif-B-yogun` 289:2 · boş 289:184 | `ui/screen/BusinessNearbyScreen.kt` |

Çizici: `ui/salon/IzometrikSalon.kt` — P(x,y,z) = (ox + (x−y)·tw/2, oy + (x+y)·tw/4 − z·tw/44),
sağ yüz 0.64 / ön yüz 0.8 gölge, x+y ile ressam sıralaması, çokgen içi nokta ile dokunma,
ters projeksiyonla hücre bulma.

---

## Doğrulama

- pytest: `tests/test_calisan_auth.py` (5) + `tests/test_doluluk.py` — hepsi geçti.
- Emülatör (yerel yığın), 2026-09-26: çalışan akışı (şifre değiştirme → sayaç → salon → rapor →
  çıkış); çalışan aç / yetki / şifre sıfırla (eski şifre 401) / sil (açık oturum anında 403);
  düzenleyicide masa ekle / şekil / oturma / yön / koltuk / sürükle-bırak / sil (onaylı);
  sınır dışı değişiklik reddedilip ekran geri dönüyor; kat/bölüm ekle ve boş olanı sil;
  haber ver → kuyruk boşalınca `push.doluluk_sakin` ve abonelik siliniyor; bayat veri gri;
  keşifte rozet, "şimdi sakin" + manzara filtresi ve boş durum.

### Açık notlar

- **Tekrarlanamayan bir olay:** emülatör yeni açılmışken ve sistem ANR verirken, yeni eklenen
  masaya yapılan şekil/oturma değişikliği başka bir masaya (BAR) yazıldı. İki denemede tekrar
  etmedi; kök neden bulunamadı. Tekrar görülürse `SalonDuzenViewModel.guncelle` seçili masa
  kimliğini ekrandaki karttan almalı.
- Keşif rozetinde son güncelleme zamanı yok; bayat veride yalnız "eski veri" yazıyor
  (Figma'da "· 2 saat önce"). İstenirse `DolulukRozetOut`'a `guncellendi_at` eklenir.
- Kullanıcının profil tamamlama ekranında şehir listesi emülatörde açılmadı (Faz 10 dışı, incelenmedi).
