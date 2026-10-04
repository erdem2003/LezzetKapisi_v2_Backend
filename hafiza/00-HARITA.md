# Lezzet Kapısı v2 — Hafıza Haritası

Bu klasör (`hafiza/`) Obsidian'da vault olarak açılır. Bu not giriş kapısıdır:
her hafıza dosyası buradan bağlanır, grafik görünümünde merkez düğüm budur.

Kurallar:
- **Tek doğruluk kaynağı repodur.** Ayrı bir vault açılmaz, not repo dışına taşınmaz.
- Linkler standart Markdown (`[ad](dosya.md)`) — GitHub'da ve Claude'da da çalışır.
- Karar yeri değişmez: durum → [DURUM](DURUM.md), yol haritası → [RAKIP_ANALIZI](RAKIP_ANALIZI.md).
- Referans dosyaları büyüktür; Claude onları gerektiğinde okur, otomatik yüklemez.

## Nereden başlamalı

| Soru | Not |
|------|-----|
| Şu an neredeyiz, hangi kararlar verildi? | [DURUM](DURUM.md) |
| Sırada ne var, hangi madde hangi fazda? | [RAKIP_ANALIZI](RAKIP_ANALIZI.md) |
| Çalışma kuralları | [rule](rule.md) |

## Mimari ve veri

- [mimari](mimari.md) — mikroservis şeması, event / Redis Streams akışı
- [Mimari tuvali](mimari.canvas) — gateway → servisler → stream'ler → worker'lar (görsel)
- [veri_modeli](veri_modeli.md) — PostgreSQL tabloları, servis başına şema
- [backend](backend.md) — teknoloji gerekçeleri, Redis topolojisi, cache, PostGIS
- [mobil](mobil.md) — Android / Compose rehberi (kod ayrı repoda: `LezzetKapisiv2`)
- [legacy_analiz](legacy_analiz.md) — v1 analizi, tekrarlanmayacak hatalar

## Fazlar

| Faz | Konu |
|-----|------|
| [faz0](faz0.md) | Teslim edilebilirlik (kritik yol) |
| [faz1](faz1.md) | Pazarlıksız çekirdek |
| [faz2](faz2.md) | Farklılaşma |
| [faz3](faz3.md) | Olgunluk / rakip paritesi |
| [faz4](faz4.md) | Mühendislik vitrini (jüri tarafı) |
| [faz5](faz5.md) | Yönetim (Admin) |
| [faz6](faz6.md) | Ürün zekâsı + admin genişletmesi |
| [faz7](faz7.md) | Canlı sinyal + bildirim + sesli chatbot |
| [faz8](faz8.md) | Message Service: arkadaşlık + gerçek zamanlı sohbet |

## Tasarım dokümanları

- [cekilis](cekilis.md) — #51 İşletme Çekilişi (commit-reveal, QR kupon, para akmaz)
