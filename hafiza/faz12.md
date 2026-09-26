# Faz 12 — "Nerede yesek?" Grup Kararı

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz11.md`
>
> Arkadaşlar birlikte nerede yiyeceklerine karar verir. Kazanan yere tek dokunuşla rezervasyon yapılır
> ya da yol tarifi alınır. Rakiplerde bu akışın tamamı yok.
>
> **Durum:** 🔄 tasarım (Figma seçimi bekleniyor). **Son güncelleme:** 2026-09-26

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

## Durum

- [ ] Figma alternatifleri → seçim
- [ ] Backend (message + business + worker) + testler
- [ ] Mobil
- [ ] ngrok'ta telefonla uçtan uca → render'a birleştirme → canlı
