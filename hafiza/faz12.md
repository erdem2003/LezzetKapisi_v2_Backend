# Faz 12 — "Nerede yesek?" Grup Kararı

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz11.md`
>
> Arkadaşlar birlikte nerede yiyeceklerine karar verir. Kazanan yere tek dokunuşla rezervasyon yapılır
> ya da yol tarifi alınır. Rakiplerde bu akışın tamamı yok.
>
> **Durum:** ✅ backend + mobil bitti, telefonda uçtan uca doğrulandı (canlıya birleştirme ayrı adım). **Son güncelleme:** 2026-10-04

## Kullanıcı kararları (2026-09-26)

| Konu | Karar |
|------|-------|
| Grup modeli | **Bağımsız karar odası.** Grup sohbeti yok; davetliye birebir sohbette karar kartı ve push gider |
| Adaylar | Elle eklenir (favori/arama) ve **"Öner"** düğmesi (nearby filtreleri: bütçe, şimdi sakin, rezervasyon açık) |
| Oylama | **Çoklu onay:** herkes "olur" dediklerini işaretler, en çok onay kazanır; eşitlikte puanı yüksek olan |
| Chef rezervasyon (#88) | Bu fazda yok; havuzda ⏸ |

## Mimari (özet — ayrıntı onaylı planda)

- **Yer: message servisi.** Arkadaşlık, birebir sohbet, gerçek zamanlı yayın ve push zaten orada.
- **Tablolar:** `kararlar` · `karar_uyeler` (2–8) · `karar_adaylar` (2–6) · `karar_oylar`.
- **Sohbet kartı:** `messages.kind`'e `karar_card` eklenir.
- **İşletme bilgisi:** business'a iç `karar/ozet` ucu açılır (DB'ler arası JOIN yok).
- **Süre dolması:** cronjob yok. Cekilis-worker'ın `karar:zamanlayici` turu işler; okumada da tembel kapanır.
- **Rezervasyona köprü:** Faz 11 ekranı kişi sayısı ve saatle ön doldurulur.

## Uygulanan backend

| Parça | Yer |
|------|-----|
| Tablolar + `karar_card` | `services/message/migrations/20260926160000_kararlar.sql` |
| Kurallar, sayım, `kazanan_sec` (saf) | `services/message/repository/karar_repo.py` |
| Uçlar | `services/message/routers/kararlar.py` |
| İşletme özeti | business `GET /business-api/internal/karar/ozet?ids=` → message `business_client.karar_ozeti` (30 sn önbellek) |
| "Öner" filtresi | `GET /business-api/nearby?rezervasyon=true` |
| Zamanlayıcı | `karar:zamanlayici` ZSET → cekilis-worker `karar_tick` → `POST /message-api/internal/karar/zamanlayici` |
| Push | `push.karar_davet` (davetliye) · `push.karar_sonuc` (herkese) |
| KVKK | `internal_hesap_sil` → üyelik + oylar silinir, kurduğu açık kararlar iptal |
| Testler | `tests/test_karar.py` (13) |

**Uçlar (`/message-api`):** `POST /kararlar` · `GET /kararlar` · `GET /kararlar/{id}` ·
`POST /kararlar/{id}/adaylar` · `PUT /kararlar/{id}/oylarim` · `POST /kararlar/{id}/kapat` · `DELETE /kararlar/{id}`.

**Kurallar:**
- Sınırlar: üye 2–8 (kuran dahil), aday 2–6, oylama 30 dk–1 gün, kişi başı 3 açık karar, saatte 20 kurma.
- Yalnız arkadaş davet edilir (değilse 403). Üye olmayan kararı göremez (404).
- Oy bir küme olarak gönderilir; boş küme de oydur ("hiçbiri olmaz").
- Kapanış üç yoldan gelir: herkes oy verir, kuran kapatır, ya da süre dolar (worker ya da okumada tembel kapanma). Kapanış idempotenttir (`FOR UPDATE`).
- Kazanan: en çok onay alan. Eşitlikte görünen puan (#48) yüksek olan, o da eşitse önce eklenen.
- Kullanıcı `karar_card` mesajı gönderemez (şema deseni aynı kaldı). Kartı yalnız sunucu yazar.
- Rezervasyon köprüsü: yanıtta `kazanan_onay` (kişi sayısı) ve `kazanan.rezervasyon_aktif` döner.

## Durum

- [x] Figma alternatifleri → seçim: karar kur **1B**, karar odası **2B**, sohbet kartı **3B** (2026-10-04)
- [x] Backend (message + business + worker) + testler
- [x] Mobil (karar kur · karar odası · sonuç · sohbet kartı · Sohbetler şeridi)
- [x] Telefonla uçtan uca (2026-10-04, SM-A137F, adb reverse) — aşağıya bak
- [x] Sohbet kartı 3B (bilgi yoğun) — `ui/karar/KararMesajKarti.kt`
- [ ] render'a birleştirme → canlı

## Telefon testi (2026-10-04)

Yerel yığın + `adb reverse tcp:8080`. İkinci hesap API'den kuruldu, telefondaki hesaba
3 adaylı karar açıldı. Doğrulananlar: davet push'u · Sohbetler'de "Oyunu bekliyor · 3 aday"
şeridi ve sohbet satırı yenilemeden geldi · kart → karar odası · telefonda "Olur" → sıralama ve
"önde" rozeti · ikinci oy API'den → karar **herkes oy verince kapandı**, "Kazanan: Kordon Lezzet"
push'u, sonuç ekranı kendiliğinden açıldı · "Rezervasyon yap · 2 kişi" → rezervasyon ekranı
kişi sayısı 2 ön dolu.

Bulunup düzeltilen (mobil):
- `karar_card` mesaj balonunun İÇİNDE çiziliyordu (çift çerçeve, 250dp'ye sıkışma). Kart için
  balon şeffaf; kuranın ekranında mercan zemin/çift tik de yok (kartı sunucu yazar).
- Rezervasyon ekranı son iptal anı geçmiş saatte de "ücretsiz iptal 10:00'a kadar" diyordu
  (10:07'de 12:00 masası). Artık geçmişse "bu saat için iptal yok" / elle onayda
  "onaylanınca iptal edilemez" (backend yalnız onaylıyı reddeder, bekleyen istek geri çekilir).

### Sohbet kartı 3B (2026-10-04)

Mesaj gövdesi yalnız başlık taşıdığı için kart canlı veriyi `GET /kararlar/{id}`'den alır
(sohbette birkaç karar olur; toplu uç gerekmedi) ve sunucunun üyelere yolladığı `karar.guncel`
WebSocket olayıyla tazelenir — backend değişmedi. Üç hâl: **açık** (geri sayım rozeti, ilk 3 aday
+ onay sayısı, önde olan yeşil, "Oy ver"/"Oyumu değiştir", "1/2 oy verdi"), **kapandı** ("karar
verildi", kazanan başta yeşil, "Sonucu gör"), **iptal**. Veri gelmezse (yükleniyor ya da 404 —
artık üye değil) sade başlık kartı çizilir. "X kurdu" satırı DM'de karşı tarafın adından ya da
"Sen"den gelir; başka kurucu bilinmiyorsa satırdan düşer (üye adları için ek istek yapılmaz).
Telefonda doğrulandı: iki hâl yan yana, arkadaş oyunu değiştirince kart yenilemeden güncellendi.
