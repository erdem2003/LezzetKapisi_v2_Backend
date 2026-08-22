# Lezzet Kapısı v2 — Çalışma Kuralları (Rules)

> Bu dosyadaki kurallar **istisnasız** uygulanır. Backend ve mobil `CLAUDE.md` dosyaları bu kurallara uyar.

---

## KURAL 1 — Mobil Önyüz Tasarımında "3 Seçenek" Zorunluluğu (EN ÖNEMLİ)

Kullanıcı mobil uygulamada **herhangi bir ekranın veya önyüz bileşeninin tasarımını** istediğinde:

1. **Doğrudan tek bir tasarım yapılmaz.**
2. Daima **3 farklı tasarım seçeneği** sunulur. Her seçenek:
   - Kısa bir **isim/başlık** taşır (ör. "A: Minimal Kart", "B: Modern Grid", "C: Klasik Liste"),
   - **Görsel/yapısal farkını** net anlatır (renk, düzen, bileşen tercihi, akış),
   - Birbirinden **anlamlı ölçüde farklı** olur (üç kez aynı şeyin varyasyonu değil).
3. Seçenekler görsel olarak (mockup/şema) veya net açıklamayla sunulur; kullanıcının kıyaslayabilmesi hedeflenir.
4. **Kullanıcı bir seçeneği seçene kadar kod yazılmaz.**
5. Kullanıcı seçtikten sonra **yalnızca seçilen tasarım** Jetpack Compose ile uygulanır.

> Bu kural, "bana X ekranını tasarla / yap / oluştur" türü her mobil önyüz talebinde geçerlidir.
> Kullanıcı açıkça "seçenek sunma, direkt yap" demediği sürece 3 seçenek adımı atlanmaz.

**Akış özeti:** `Talep → 3 seçenek sun → kullanıcı seçer → seçileni Compose ile uygula.`

---

## KURAL 2 — Mikroservis Uyumu

- Her yeni backend özelliği **mikroservis mimarisine uygun** olmalıdır.
- Bir servis **başka servisin veritabanına doğrudan erişemez** (database-per-service).
- Servisler arası iletişim yalnızca **HTTP (senkron)** veya **Redis event/queue (asenkron)** ile.

---

## KURAL 3 — Sabit IP / Sırlar Yasağı

- **Hardcoded IP kullanılmaz** (v1 hatası). Servis adresleri K8s Service DNS + env/ConfigMap ile.
- Kimlik/sır dosyaları (`*.json` service account, DB şifresi, JWT secret, API key) **repoya konmaz**; K8s Secret/env kullanılır.
- `.venv`, `.env`, credential dosyaları `.gitignore` içindedir.

---

## KURAL 4 — İş Mantığının Yeri

- Hesaplama, sıralama, sınıflandırma gibi iş mantığı **backend'de** yapılır; mobil yalnızca sunar.
- Ağır/tekrarlı hesaplamalar (ortalama, etiket) **cronjob değil**, **Redis event/worker** ile yapılır.

---

## KURAL 5 — Dokümantasyon Güncelliği

- Mimari veya kapsam değiştiğinde ilgili hafıza dosyası (`backend.md`, `mobil.md`, `mimari.md`, `veri_modeli.md`) güncellenir.
- İlerleme kaydedildikçe `RAKIP_ANALIZI.md` güncellenir.

---

## İlgili Dosyalar
- `[[backend]]` · `[[mobil]]` · `mimari.md` · `veri_modeli.md` · `legacy_analiz.md` · `RAKIP_ANALIZI.md`
