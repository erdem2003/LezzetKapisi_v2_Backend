# Faz 6 — Ürün Zekâsı + Admin Genişletmesi

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz5.md`
>
> Faz 0–5 (55+ madde, admin dahil) tamamen kapsanmış bir yol haritasının üstüne, kullanıcının
> "başka neler ekleyebiliriz?" sorusuyla **yeni özellik keşfi** yapıldı. Var olan
> `RAKIP_ANALIZI.md` matrisi tekrarlanmadı — önce kod tabanındaki "ucuz malzemeler" çıkarıldı
> (BERT 8-etiket taksonomisi, YOLO, Whisper transkripsiyon, PostGIS `district` sütunu, admin
> rolü) ve `rakip-bosluk-analizi` skill'inin üç-kapı ölçütüyle (Görünürlük · Oturma · Kimlik)
> dört aday elendi. Kullanıcı dördünü de onayladı.
>
> **Devir:** `backend-mikroservis` + `mobil-compose`, tek oturumda uçtan uca.
> **Durum:** **4/4 ✅**
> **Son güncelleme:** 2026-09-17

---

## Fazın maddeleri

| Sıra | # | Madde | Maliyet | Durum | Bağımlılık |
|------|---|-------|---------|-------|------------|
| 1 | **#59** | Sesli arama | 🟢 | ✅ | — |
| 2 | **#56** | Hijyen/şikâyet uyarı rozeti | 🟢 | ✅ | — |
| 3 | **#57** | Admin moderasyon kuyruğu | 🟢 | ✅ | #52 (admin rolü) |
| 4 | **#58** | Şehir/ilçe duygu haritası (admin) | 🟡 | ✅ | #52, #57'nin admin router'ı |

Hiçbiri yeni tablo, yeni servis ya da yeni Redis stream gerektirmedi — dördü de var olan
repository fonksiyonu/deseninin genişlemesi.

---

## #59 — Sesli arama 🟢 ✅

**Ne:** Ara ekranına mikrofon butonu; konuşma metne çevrilip arama kutusunu doldurur, arama
otomatik tetiklenir.

**Neden ucuz:** `POST /chatbot/transcribe` (Whisper) zaten vardı ve #26 (sesli yorum) akışında
mobil tarafta kullanılıyordu. **Backend'e hiç dokunulmadı** — aynı uç tekrar kullanıldı.

**Dokunulan:** `SearchViewModel.kt` (`sesiMetneCevir()` — transcribe çağrısı, sonucu query'e
yazıp `search()` tetikler) · `SearchScreen.kt` (`SesliAramaDugmesi` composable — #26'daki
`SesliYorumDugmesi` deseninin birebir kopyası: mikrofon izni, tap-to-record/tap-to-stop, Mic →
Stop → yükleniyor ikon geçişleri).

**Sonuç (2026-09-17).** Emülatörde canlı doğrulandı: mikrofon butonuna basınca RECORD_AUDIO izin
diyalogu doğru çıktı, "While using the app" onaylanınca buton kırmızı kare (Stop) durumuna
geçti, durdurulunca yükleniyor durumuna geçti ve gerçek `POST /chatbot/transcribe` isteği
chatbot servisine ulaşıp **200** döndü (`duration_ms: 7529.8`), UI çökmeden normal mikrofon
durumuna geri döndü. Emülatörde gerçek mikrofon girişi olmadığı için dönen metin boştu
(arama kutusu boş kaldı, `query.isNotBlank()` false → arama tetiklenmedi) — bu ortamın sınırı,
kod yolu (izin → kayıt → transcribe → sonuç) uçtan uca çalıştığı doğrulandı. `BUILD SUCCESSFUL`,
0 hata.

---

## #56 — Hijyen/şikâyet uyarı rozeti 🟢 ✅

**Ne:** BERT'in "hijyen" etiketinde son dönemde artış tespit ettiği işletmelerde, işletme detay
sayfasında tüketiciye görünür bir uyarı rozeti.

**Neden ucuz:** `businesses_repo.label_trend()` (#12/#27) haftalık etiket sayılarını zaten
üretiyordu — aynı `FILTER (WHERE i = ANY(labels))` deseni basit bir eşik sorgusuna indirgendi.
Veri hazırdı, yalnız **tüketiciye taşınmıyordu**.

**Backend:** `businesses_repo.hijyen_uyarisi(db, business_id) -> bool` — son 7 gün hijyen
(index 0) sayısı ≥3 VE önceki 7 güne göre ≥2× artış. `GET /businesses/{id}` yanıtına
`hijyen_uyarisi: bool` alanı eklendi (best-effort — hesaplama patlarsa `False` döner, sayfa
yine açılır).

**Mobil:** `BusinessPageScreen.kt` — `hijyen_uyarisi == true` ise semantic **amber**
(`OlumsuzRenk`, marka kırmızısından bilerek ayrıştırılmış ton) banner: "Son günlerde hijyen
şikâyetleri arttı."

**Sonuç (2026-09-17).** Gerçek test verisiyle doğrulandı: `business_comments` tablosuna elle
satır eklenip silinerek eşik geçişi (False→True→False) DB seviyesinde test edildi. Emülatörde
eşiği aşan işletmede rozet göründü, aşmayan işletmede görünmedi. `BUILD SUCCESSFUL`, 0 hata.

---

## #57 — Admin moderasyon kuyruğu 🟢 ✅

**Ne:** Admin, TÜM işletmelerdeki bildirilmiş (reported) yorumları tek kuyrukta görüp
kaldırma/onaylama kararı verebilir.

**Neden çok ucuz — en değerli bulgu:** `br.list_reports` / `br.resolve_report` **repository
fonksiyonları zaten yazılmıştı** (#3'ten, moderasyon özelliğinin bir parçası), yalnızca
`require_internal_token` korumalı `/internal/reports` uçlarından erişilebiliyordu (servisler
arası kullanım için, dışarı kapalı). Bu maddenin tamamı, **aynı fonksiyonları** yeni bir
`require_role("admin")` korumalı dışa açık uca bağlamaktan ibaret kaldı — **sıfır yeni
repository kodu**. İki uç bilerek yan yana bırakıldı: internal olan (script/servisler-arası)
dokunulmadan durdu, admin olan (mobil panel) yeni eklendi.

**Backend:** `services/business/routers/admin.py` (yeni) — `GET /business-api/admin/reports`
+ `POST /business-api/admin/reports/{report_id}/resolve`, ikisi de `require_role("admin")`
(`shared/auth_dep.py` — #52'de kurulan generic dependency, business servisinde sıfır ek kurulum
ile çalıştı). Gateway'de **değişiklik gerekmedi** — `/business-api/` prefix'i zaten kapsıyor,
yalnız `/internal/*` engelleniyor.

**Mobil:** `AdminHomeScreen.kt`'ye "Moderasyon Kuyruğu" kartı → `AdminModerationScreen.kt` +
`AdminModerationViewModel.kt` (optimistik güncelleme: karar verilince öğe listeden hemen
kaldırılır, ağ hatasında geri eklenir).

**Sonuç (2026-09-17).** Uçtan uca gerçek veriyle doğrulandı: elle bir `pending` rapor satırı
oluşturuldu → mobilde doğru göründü → "Kaldır" butonuna basılıp gerçek `POST
.../resolve` isteği 204 döndü → DB'de `business_comments.status='reviewed'` olarak güncellendiği
doğrulandı → ekrana yeniden girince liste boş (`EmptyState`) göründü. `BUILD SUCCESSFUL`,
0 hata.

---

## #58 — Şehir/ilçe duygu haritası (admin) 🟡 ✅

**Ne:** Admin panelinde seçilen şehirdeki her ilçenin en baskın şikâyet etiketini ve yorum
sayısını gösteren liste.

**Neden mümkün, en pahalı aday:** `businesses.district` zaten vardı; `label_trend`'in
`GROUP BY` deseni haftaya göre değil **ilçeye göre**, tek işletme yerine **tüm işletmeler**
üzerinden çalıştırıldı — PostGIS/district + BERT labels + admin rolünü aynı anda birleştirdiği
için diğer üçünden daha büyük bir sorgu/ekran tasarımı gerektirdi.

**Backend:** `businesses_repo.duygu_haritasi(db, plaka, gun) -> list[Record]` —
`business_comments JOIN businesses`, `WHERE businesses.city = plaka` (not: `city` sütunu
plaka kodu tutuyor, "34" gibi — şehir adı değil), `GROUP BY district` + her etiket için aynı
`FILTER` deseni. Yeni uç: `GET /business-api/admin/duygu-haritasi?sehir=X&gun=30`
(`require_role("admin")`, #57'nin `admin.py`'sine eklendi).

**Mobil:** `AdminHomeScreen.kt`'ye "Duygu Haritası" kartı → `AdminSentimentMapScreen.kt` +
`AdminSentimentMapViewModel.kt` — il seçici (`DropdownChip`) + ilçe listesi (en baskın etiket
`maxByOrNull` ile hesaplanır, semantic renk: yeşil "Genel olumlu" baskınsa, amber diğer
etiketlerde).

**Sonuç (2026-09-17).** curl ile doğrulandı (`sehir=34` → gerçek Arnavutköy satırı) ve aynı veri
emülatörde mobil UI'da doğru göründü ("Arnavutköy · 1 yorum · En baskın: Genel olumlu (1)",
yeşil). `BUILD SUCCESSFUL`, 0 hata.

---

## Ortak notlar

- #57 ve #58, admin JWT'sinin **business servisine** ulaşmasını gerektiriyordu —
  `shared/auth_dep.py` zaten tüm servislerde ortak olduğu için `require_role("admin")` business
  servisinde sıfır ek kurulumla çalıştı (Faz 5'te auth servisi için kurulan aynı mekanizma).
- Yeni design-system bulgusu (bu fazda fark edildi, **düzeltilmedi**): Material3 `DropdownMenu`
  bileşenleri (`AdminSentimentMapScreen`'deki il seçici dahil) varsayılan lavanta/mor bir
  `surfaceContainer` arka planıyla render oluyor, tema tarafından override edilmemiş — erken
  session'daki `secondaryContainer` chip-rengi hatasından FARKLI, ayrı bir kapsam-dışı bulgu.
- Hiçbiri yeni migration/tablo gerektirmedi (`business_comment_reports` zaten #3'te vardı).

## Denetim (kod-denetci)

`services/business/routers/admin.py` + `businesses_repo.py`'deki #56-#58 eklemeleri
denetlendi. Mimari/güvenlik sorunu yok (mikroservis sınırı temiz, SQL enjeksiyon riski yok —
`duygu_haritasi`'daki dinamik SELECT sabit `LABEL_ADLARI` listesinden, kullanıcı girdisi değil;
`require_role("admin")` doğru, internal-token uçlarla çakışma yok). İki bulgu:

- **Admin uçlarının yetki testi yoktu** → `tests/test_business_admin.py` eklendi (5 test:
  user/business rolü 403, admin rolü 200 — `/reports`, `/reports/{id}/resolve`,
  `/duygu-haritasi`). `pytest tests/ -k business` → 22 geçti, 0 hata.
- **`admin.py`'deki `list_reports`/`resolve_report`, internal uçların (`businesses.py`)
  serileştirme kodunu birebir kopyalıyor** — bilinçli tercih olarak bırakıldı (planın kendi
  gerekçesi: internal ve admin yolları bilerek ayrı tutuldu, bkz. #57 bölümü); risk düşük,
  ortak yardımcıya çıkarma ileride bir alan eklenirse değerlendirilebilir.
- Kozmetik: `sehir` parametresine `internal_list_businesses`'daki gibi `min_length=1,
  max_length=2` kısıtı eklenmedi (enjeksiyon riski yok, yalnız tutarsızlık) — düzeltilmedi.

## Test için oluşturulan hesap

Mobil doğrulama için `auth_db.credentials`'a doğrudan `f6voice.test@gmail.com` (rol: `user`,
`email_verified: true`) eklendi — gerçek e-posta doğrulama akışı SMTP'ye bağlı olduğu için
Whisper/mikrofon testinde atlandı. Kalıcı bir hesap değil, temizlenebilir.
