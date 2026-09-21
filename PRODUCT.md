# Product

<!-- impeccable:product-schema 1 -->

## Platform

android

## Users

[Çıkarım — bu oturumun konuşma geçmişinden.] İki ana kullanıcı grubu: (1) yemek/restoran
müşterileri — işletme arayan, yıldız/yorum/fiyat-performans değerlendirmesi yapan, yemek
fotoğrafıyla arama yapan tüketiciler; (2) işletme sahipleri — kendi profillerini/menülerini
yöneten, istatistiklerini izleyen, çekiliş/kampanya açan taraf. Ayrıca sınırlı bir admin rolü
(moderasyon, duyuru, gözlemlenebilirlik).

## Product Purpose

[Çıkarım.] "Lezzet Kapısı" — Türkçe bir yemek/restoran değerlendirme platformu. İşletmeleri
yıldız (0–5), yorum ve fiyat/performans (0–10) ile değerlendirmeyi; QR ile "yerinde
doğrulanmış" yorum/oy ayrımını; yapay zekâ destekli (BERT etiketleme, YOLO fotoğrafla arama,
RAG tabanlı sohbet asistanı) keşfi mümkün kılar.

## Positioning

[Çıkarım.] Rakiplerinden (Yelp/Google Maps benzeri) farkı: "doğrulanmış değerlendirme" —
masadaki QR ile ziyaretini kanıtlayan yorumlar puana daha ağır sayılır; ayrıca commit-reveal
tabanlı kanıtlanabilir çekiliş sistemi ve BERT/YOLO destekli otomatik içgörüler (hijyen uyarı
rozeti, duygu haritası) sunar.

## Operating Context

[Çıkarım.] Mobil-öncelikli (Jetpack Compose, Android). Kullanıcı işletme arar/keşfeder, yorum
yazar, çekilişe katılır; işletme menü/profil yönetir, istatistik izler; admin moderasyon ve
duyuru yönetir.

## Brand Commitments

Ürün adı: **Lezzet Kapısı**. Var olan (bu görev için BİLİNÇLİ OLARAK terk edilecek referans)
kimlik: mercan kırmızısı ana renk (#D6473C), buz mavisi container (#D8EEF4), kapı kemeri +
puanlama yıldızı logosu ("Balık Pazarı" iç kod adı). Bu görevin amacı bu kimlikten TAMAMEN
FARKLI 20 alternatif tema üretmek — mevcut kimlik korunacak bir kısıt DEĞİL, kıyaslanacak bir
başlangıç noktası.

## Evidence on Hand

Yok — bu görev gerçek ürün verisi/ekran görüntüsü kullanmıyor, yalnızca 20 bağımsız tema
önizlemesi (renk paleti + tipografi + örnek bileşenler: app bar, kart, buton, alt gezinme
çubuğu) üretiyor.

## Product Principles

- Türkçe, yemek/restoran bağlamı — temalar bu bağlamda inandırıcı olmalı (rastgele soyut UI
  kitleri değil).
- Her tema gerçek bir Compose bileşen setiyle (app bar, işletme kartı, buton, alt gezinme)
  önizlenebilir olmalı — yalnızca renk çipi değil.
- 20 tema birbirinden GERÇEKTEN ayrışmalı (palet + ton + kişilik), tekrar eden varyasyon değil.

## Accessibility & Inclusion

[Belirtilmedi — bu görev için özel bir erişilebilirlik gereksinimi tanımlanmadı.]
