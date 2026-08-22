---
name: uctan-uca-ozellik
description: Yeni bir özellik, servis, endpoint ya da ekran istendiğinde çalışan ANA İŞ AKIŞI. Keşif → plan → fazlara bölme → uygulama → test → denetim → doküman sırasını yönetir. Kullanıcı "şunu ekle", "yeni servis", "yeni endpoint", "X yapabilsin", "şu özelliği yap", "bildirim gönder", "uçtan uca", "hem backend hem mobil" gibi bir istekte bulunduğunda ve iş birden çok dosyaya dokunacaksa MUTLAKA bu skill'i kullan — kullanıcının ajan/skill adı söylemesini BEKLEME. Tek satırlık düzeltmelerde ve salt okuma sorularında kullanma (fazlara bölmek gereksiz sürtünme olur). İki depo arasındaki sınırı, faz sayısını ve "bitti"nin tanımını bu skill yönetir.
---

# Özellik İş Akışı (uçtan uca teslim)

```
İSTEK → KEŞİF → PLAN → FAZLAR → UYGULA → TEST → DENETİM → DOKÜMAN → BİTTİ
```

Bu akış **otomatik** işler; kullanıcının ajan adı söylemesi gerekmez.

---

## Adım A — İşin büyüklüğüne karar ver (ilk ve en önemli karar)

Faz sayısı işin büyüklüğüne göre belirlenir. **Gereksiz faz açmak, iş yapmamanın kibar hâlidir.**

| Büyüklük | Örnek | Akış |
|---|---|---|
| **Küçük** | Var olan uca alan ekle, metin düzelt, tek dosyalık düzeltme | Uygula → `pytest` → bitti. Keşif ajanı çağırma, plan sunma. |
| **Orta** | Yeni uç + mevcut tabloya sütun; mobilde bir ekran değişikliği | Kısa keşif → 1 paragraf plan → Backend → Test → Mobil → Doğrula → Hafıza |
| **Büyük** | Yeni tablo/servis/worker/stream; birden çok ekran | `ozellik-planlayici` ajanı → plan → 5-9 faz → her fazdan sonra doğrulama → `kod-denetci` → hafıza |

Yanlış tarafa düşmenin bedeli asimetrik: küçük işi fazlara bölmek zaman kaybı, **büyük işi
tek seferde yapmak yarım kalmış özellik.** Şüphedeysen bir üst kademeyi seç.

---

## Adım A2 — UI var mı? (varsa Figma akışına dallan)

```
İş → UI içeriyor mu? → EVET → figma-ui-workflow (3 Figma alternatifi → seçim)
                     → HAYIR → doğrudan Adım B
```

| Durum | Nereye |
|---|---|
| Backend-only (uç, migration, worker, event) | Bu akış devam — Figma'ya gitme |
| Var olan bileşene rozet/satır ekleme | `ekran-tasarim-3-secenek` (ASCII, hızlı) |
| **Yeni ekran** ya da ekranın **görünümü değişiyor** | **`figma-ui-workflow`** |

⚠️ UI dalı seçilirse **kullanıcı seçim yapmadan Compose kodu yazılmaz** (`rule.md` KURAL 1).
Ama bu, backend'i beklemek anlamına gelmez: kullanıcı tasarımı seçerken backend dilimi
yazılabilir — iki iş paraleldir.

---

## Adım B — Keşif (yalnız orta/büyük işlerde)

`ozellik-planlayici` ajanını çağır. O ajan kod yazmaz; nereye dokunulacağını bulur ve faz
planı döndürür. **Keşfi ana konuşmada yapma** — onlarca dosya okuması context'i doldurur.

Zaten bildiğin bir şeyi keşfettirme: `hafiza/DURUM.md` ve `veri_modeli.md`
mimariyi anlatıyor.

---

## Adım C — Planı göster, sonra devam et

Planı **kısa** sun (özet + dokunulacaklar + fazlar) ve **devam et**. Onay bekleme.

**Onay bekle** — yalnız bu üç durumda:
1. Yeni **ekran/önyüz tasarımı** var (`rule.md` KURAL 1: önce 3 seçenek).
2. **Mimari değişiklik**: yeni servis, yeni stream, veri başka DB'ye taşınıyor, mevcut
   sözleşme kırılıyor.
3. **Geri alınamaz** bir şey: veri silme, migration'da `DROP`, üretim verisine dokunma.

Bunun dışında her adımda durup onay istemek, sistemin amacını bozar.

---

## Adım D — Fazları sırayla uygula

**Bir faz doğrulanmadan sonrakine geçme.** Bu kuralın sebebi somut: bu depoda "yazıldı,
commit'lendi, hiç çalıştırılmadı" bir kez oldu ve haftalarca açık madde olarak durdu.

Faz bitiminde ölçülebilir bir kanıt üret:

| Faz | Kanıt |
|---|---|
| DB | `docker compose run --rm migrate` → "uygulandı" |
| Backend | `python -m pytest -q` → sayı söyle |
| API | gateway'den `curl` → beklenen durum kodu |
| Mobil | `gradlew assembleDebug` → BUILD SUCCESSFUL **ve** `grep -cE "^e: "` = 0 |
| Entegrasyon | canlı yığında uçtan uca akış |

Faz kırıldıysa **dur ve sebebini söyle.** Kırık fazın üstüne inşa etmek, hatayı iki kat
pahalı hâle getirir. Teşhis belirsizse `test-ajani`.

---

## Adım E — Denetim (orta/büyük işlerde)

`kod-denetci` ajanını çağır — yalnız bu özellikte değişenlere bakar. Bulguları ciddiyet
sırasına göre raporlar, kodu değiştirmez. 🔴 bulgular düzeltilmeden özellik bitmiş sayılmaz.

---

## Adım F — Hafıza (atlanmaz)

`hafiza-senkron` skill'i. Ne kaydedileceğine dair tek ölçüt: **gelecekteki bir özellikte
gerçekten gerekecek mi?** Kodun kendisinin anlattığı şeyi yazma; **kararı ve gerekçesini** yaz.

---

## Bağlam ekonomisi (bu akışın her adımında geçerli)

| Kural | Gerekçe |
|---|---|
| Tüm projeyi tarama | Özellik adından hangi servis olduğu bellidir |
| Önce `grep`, sonra `Read` | Dosyayı açmadan içinde olduğunu doğrula |
| Büyük dosyada yalnız ilgili aralık | `Read` + `offset`/`limit`, `sed -n` |
| Aynı dosyayı iki kez okuma | Okuduğunu hatırla |
| Büyük araştırmayı **subagent'a** yaptır | Onun okuduğu senin context'ine girmez |
| Ana konuşmaya yalnız sonuç dön | Kod dökme; dosya:satır + tek cümle |
| `cat` yerine `head`/`sed`/`grep` | Bash çıktısı context'in en büyük tüketicisi |
| Biten özelliğin ayrıntısını taşıma | Kararı hafızaya yaz, ayrıntıyı bırak |

---

# Uçtan Uca Özellik Teslimi (ayrıntı)

Bu proje iki depoda yaşıyor:

- `C:\Users\user\Desktop\LezzetKapisiv2Backend` — FastAPI mikroservisler
- `C:\Users\user\Desktop\LezzetKapisiv2` — Android / Jetpack Compose
- `C:\Users\user\Desktop\LezzetKapisiv2Backend\hafiza` — ortak hafıza dosyaları (her ikisinin dışında)

Bir özellik yalnız backend'de bitmiş olmaz; **kullanıcı ekranda görmediyse özellik yoktur.**
Bu skill o teslimin sırasını ve "bitti"nin tanımını tutuyor.

---

## Adım 0 — Kapsam sözleşmesi (kod yazmadan önce)

Kullanıcıya **kısa** bir özet ver ve devam et; onay bekleme (aşağıdaki tek istisna hariç):

1. **Ne yapılacak** — tek cümle, kullanıcı gözünden. *"Kullanıcı bir işletmeyi favorilere ekleyip profilinde görebilecek."*
2. **Nereye dokunulacak** — hangi DB, hangi servis, hangi ekran(lar).
3. **Neye dokunulmayacak** — kapsam sınırı. (Favori var, "liste/koleksiyon" yok.)
4. **Mimari karar** — varsa tek cümle: *"Favori `user_db`'de, çünkü kullanıcının verisi;
   hedef detayını mobil ilgili servisten çeker, cross-DB join yok."*

⚠️ **Tek zorunlu duraklama:** özellik **yeni bir ekran veya önyüz tasarımı** içeriyorsa,
`rule.md` KURAL 1 gereği mobil tarafta önce **3 tasarım seçeneği** sunulur ve kullanıcı
seçmeden Compose kodu yazılmaz. Bunu Adım 0'da haber ver, tasarım adımını Adım 2'ye kadar
erteleme — çünkü kullanıcı seçerken sen backend'i yazabilirsin.

---

## Adım 1 — Backend dilimi

`backend-dilim` skill'ini izle: migration → repository → schema → router → test → kontrol listesi.

Bu adım bitmeden mobile geçme. Sebebi pratik: mobil DTO'ları uçun **gerçek** yanıtından
yazılır; tahmin edilen alan adları sonradan bir tur düzeltme demektir.

**Bitti ölçütü:** `python -m pytest` yeşil **ve** uç gerçekten çağrıldı:

```bash
# gateway üzerinden, mobilin göreceği yoldan
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8080/user-api/favorites | head
```

Gateway üzerinden çağır, doğrudan servis portundan değil — mobilin gördüğü yol budur ve
`nginx.conf`'ta location eklemeyi unutmak sık yapılan hatadır.

---

## Adım 2 — Mobil dilimi

Yön: **dıştan içe değil, içten dışa.** Ağ katmanı çalışmadan ekran yazmak, hata ayıklamayı
iki katmana yayıyor.

1. **DTO** — `network/<servis>/XDtos.kt`, Gson + `@SerializedName`.
   ⚠️ Yanıtta eksik olabilecek alanları **nullable** yap; Gson Kotlin varsayılanını yok sayıp
   null atıyor.
2. **Api** — `network/<servis>/XApi.kt`, `@Header("Authorization") auth: String` parametresini
   yazmayı unutma (bu depoda interceptor yok).
3. **Repository** — `Result<T>` dönen tek satırlık `ApiHelper.*` sarmalayıcı. Yeni repository
   ise `LezzetApp.kt`'ye `by lazy` ekle.
4. **ViewModel + Ekran** — `ekran-dilimi` skill'ini izle (mobil deposunda).
   Yeni ekran tasarımı gerekiyorsa önce `ekran-tasarim-3-secenek`.

**Bitti ölçütü:** `gradlew.bat assembleDebug` başarılı.

---

## Adım 3 — Gerçek cihazda doğrulama

Derlenmiş olmak yetmez; bu depoda "yazıldı, commit'lendi, hiç çalıştırılmadı" bir kez oldu
ve hâlâ açık madde olarak duruyor.

**Yerel çalıştırma tuzağı:** servisleri `--host 0.0.0.0` ile başlat ve **eski süreçleri
öldür**. Aksi hâlde telefon, hâlâ ayakta olan eski bir "gölge servise" bağlanır ve
değişikliğin görünmez.

Kullanıcıya test edilecekleri **madde madde** ver — tıklanacak yer, beklenen sonuç, ve
özellikle **hata yolları**: yetkisiz erişim, ağ yokken davranış, ikinci kez gönderme.

---

## Adım 4 — Hafızayı güncelle (atlanmaz)

`rule.md` KURAL 5. Özellik bittiğinde:

- `hafiza/RAKIP_ANALIZI.md` — §2 durum panosunda maddenin durumunu ✅ yap,
  "son güncelleme" tarihini değiştir.
- `hafiza/fazN.md` — maddenin kendi bölümüne sonuç notu ekle (bitti sayılma
  ölçütü karşılanmadıysa madde ✅ olmaz).
- `hafiza/DURUM.md` — yeni mimari karar ya da ölçülen sayı varsa.
- `hafiza/veri_modeli.md` — yeni tablo/sütun eklendiyse.

Bir mimari karar verildiyse (özellikle "şunu bilerek yapmadık" türü), **gerekçesiyle** yaz.
Bu dosyaların değeri kararların kendisinde değil, gerekçelerinde.

---

## Commit

İki depo **ayrı commit** alır; mesajlar Türkçe conventional:

```
feat: favori ekleme/çıkarma (user_db + uçlar + testler)     # backend deposu
feat: favori kalbi ve profilde favoriler listesi            # mobil deposu
```

Kullanıcı istemedikçe commit atma; `master` üzerindeyken önce dallanmayı öner.

---

## Sık düşülen tuzaklar

| Tuzak | Belirti | Çare |
|-------|---------|------|
| Uç gateway'e eklenmedi | Mobilde 404, servis portunda 200 | `gateway/nginx.conf` location |
| DTO alan adı uydurma | Alan hep null | Uçtan gelen gerçek JSON'a bak |
| Gson + Kotlin varsayılanı | `List` beklerken NPE | Alanı nullable + `?: emptyList()` |
| Liste ucu id döndürüp mobilin N istek atması | Ekran yavaş | Toplu okuma ucu (`?ids=`) ekle |
| Sıralı `await` zinciri | Ekran geç açılıyor | `async { }` + `await()` ile paralelleştir |
| Ekranı 3 seçenek sunmadan yazmak | İş çöpe gider | KURAL 1 — istisnasız |
| Eski uvicorn süreci ayakta | Değişiklik telefonda görünmüyor | Süreçleri temizle, `--host 0.0.0.0` |
