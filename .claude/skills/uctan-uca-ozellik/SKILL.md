---
name: uctan-uca-ozellik
description: Bir Lezzet Kapısı v2 özelliğini backend + mobil birlikte, uçtan uca teslim etme akışı — kapsam sözleşmesi → backend dilimi (DB/uç/test) → mobil dilimi (DTO/Repository/VM/ekran) → gerçek cihazda doğrulama → hafıza dosyalarının güncellenmesi. Kullanıcı bir özelliği "uçtan uca", "tam", "hem backend hem mobil" ya da "kullanıcı görsün" diye istediğinde, veya RAKIP_ANALIZI.md'deki Faz 1 maddelerinden biri (#8 etiket gösterimi, #5 favori, #2/#3/#4 güven katmanı, #1 zengin profil, #12 istatistik paneli, #18 hesap silme) çalışılacağında MUTLAKA bu skill'i kullan. İki depo arasındaki sınırı ve teslim tanımını bu skill yönetir.
---

# Uçtan Uca Özellik Teslimi

Bu proje iki depoda yaşıyor:

- `C:\Users\user\Desktop\LezzetKapisiv2Backend` — FastAPI mikroservisler
- `C:\Users\user\Desktop\LezzetKapisiv2` — Android / Jetpack Compose
- `C:\Users\user\Desktop\LezzetKapisiv2Hafiza` — ortak hafıza dosyaları (her ikisinin dışında)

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

- `../LezzetKapisiv2Hafiza/RAKIP_ANALIZI.md` — §2 durum panosunda maddenin durumunu ✅ yap,
  "son güncelleme" tarihini değiştir.
- `../LezzetKapisiv2Hafiza/fazN.md` — maddenin kendi bölümüne sonuç notu ekle (bitti sayılma
  ölçütü karşılanmadıysa madde ✅ olmaz).
- `../LezzetKapisiv2Hafiza/DURUM.md` — yeni mimari karar ya da ölçülen sayı varsa.
- `../LezzetKapisiv2Hafiza/veri_modeli.md` — yeni tablo/sütun eklendiyse.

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
