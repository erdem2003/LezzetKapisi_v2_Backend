# Faz 9 — Admin Paneli Genişletmesi

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz8.md`
>
> Kullanıcı "admin için ne tarz özellikler eklenebilir" diye sordu; önerilen dört özelliğin
> **dördünü de** seçti: kullanıcı yönetimi + askıya alma, canlıda çalışan istatistik paneli,
> şüpheli etkinlik uyarıları, sistem sağlığı + denetim kaydı.
>
> **Durum:** **#71–#75 ✅** (backend + mobil). Canlıya çıkış: migration + `IP_HASH_SECRET` (isteğe bağlı).
> **Son güncelleme:** 2026-09-26

---

## Neden bu dört

Mevcut admin iki somut boşluk bırakıyordu:

1. **Canlıda metrik ekranı boştu.** `/auth/admin/metrics-ozet` Prometheus'a soruyor; Render'da
   Prometheus yok. Yeni istatistik paneli doğrudan veritabanı sayılarına dayanır.
2. **Yaptırım yoktu.** Admin şikâyet edilen içeriği kaldırabiliyordu ama tekrar eden ihlalciyi
   durduramıyordu.

Uyarılar (yaptırımın nereye bakacağını söyler) ve denetim kaydı (kim neyi karara bağladı —
yaptırım gücü veren her sistemin hesap verebilirlik karşılığı) bu ikisini tamamlıyor.

---

## Verilen kararlar

| Konu | Karar | Gerekçe |
|------|-------|---------|
| Toplayıcı | **auth servisi** (`/auth/admin/*`) | Admin rolü ve mevcut admin uçları orada; yeni servis gereksiz |
| Diğer servislerin verisi | Her serviste `routers/admin_internal.py`, router seviyesinde `require_internal_token` | Database-per-service: cross-DB JOIN yok; eklenen her uç otomatik korunur |
| Servis düşükse | O alan **NULL** ("veri yok"), ekran yine açılır | Render ücretsiz planı uyuyor; 0 göstermek yalan olur |
| Askının anında etkisi | Üç katman: `credentials.askiya_bitis` + tüm refresh token silinir + **kuyruk Redis'inde** `askida:{id}` | Access token 15 dk yaşıyor; yalnız refresh silmek 15 dk boşluk bırakırdı |
| Bayrak neden kuyruk Redis'inde | Cache Redis `allkeys-lru` → askı bayrağı sessizce silinebilirdi; kuyruk `noeviction` | Güvenlik durumu tahliye edilemez |
| Redis düşükse | `askida_mi` fail-open | Refresh zaten reddedilir; askı en geç 15 dk'da etkili |
| İstemci askıyı nasıl anlar | 403 + `X-Hesap-Askida: 1` başlığı → mobil oturumu kapatır | "Yetkin yok" 403'ü oturumu kapatmamalı; ikisi başlıkla ayrılır |
| Admin admini askıya alabilir mi | **Hayır** (`WHERE role <> 'admin'`, 404) | Kilitlenme/iç çatışma riski |
| Geri açma sırası | Önce Redis bayrağı, sonra kolon | Ters sırada Redis hatası → kolon NULL, tekrar denemede 404, bayrak TTL'e kadar kalırdı |
| Denetim kaydı | Event-driven: `stream:audit` → gömülü **audit worker** → `/auth/internal/denetim` | Proje kuralı; auth'un kendi kararları da aynı yoldan (tek yazma noktası) |
| Çift teslim | `kayit_id` istemcide üretilir, `ON CONFLICT DO NOTHING` | Streams at-least-once |
| İçerik kararı ↔ kişi | Yorum/mesaj kararında hedef rapordur; yazarın kimliği `ayrinti.kullanici_id` | Hesap geçmişinde içerik kararları da görünsün; mesaj **metni** eklenmez |
| Uyarılar | **Anlık hesaplanır** (tablo/cronjob yok); yalnız admin kararı saklanır | Proje kuralı: cronjob yok |
| Uyarı anahtarı | Olayın büyümesini içerir (`ip:<özet>:<hesap sayısı>`, `sikayet:<id>:<sayı>`) | "Yok say" denen grup büyürse yeni anahtarla geri gelir |
| IP (KVKK) | Düz IP saklanmaz: `HMAC(IP_HASH_SECRET, ip)`; 30 gün sonra kayıt yolunda tembel silme | Yalnız "aynı adresten çok hesap" için gerekli |
| İstatistik cache | Cache Redis 5 dk; **eksik sonuç cache'lenmez** | Servis uyanınca 5 dk "veri yok" görülmesin |
| DLQ yeniden deneme | Maskeli alanı (`***`) olan iş yeniden denenmez | Doğrulama kodu DLQ'ya yazılmıyor; bozuk veriyle aynı hatayı verir |
| DLQ mantığı | `shared/dlq.py` tek kaynak; `scripts/dlq.py` onu kullanır | Terminal ve panel aynı cevabı versin |
| Sağlık | `/ready` + süre; zaman aşımı → **"uykuda"**, bağlantı hatası → "yanıt yok" | Render'da uyuyan servis arıza değildir |

---

## Maddeler

| # | Madde | Durum | Ana dosyalar |
|---|-------|-------|--------------|
| **#71** | Denetim kaydı altyapısı | ✅ | `shared/event_bus.py` (`denetim_kaydi`), `workers/audit_worker/`, migration `20260925120000_admin_paneli.sql` |
| **#72** | Kullanıcı yönetimi + askıya alma | ✅ | `auth/routers/admin.py`, `auth/repository/admin_repo.py`, `shared/auth_dep.py`, `*/routers/admin_internal.py` |
| **#73** | Canlı istatistik paneli | ✅ | `shared/admin_sayilar.py`, `/internal/admin/sayilar`, `GET /auth/admin/istatistik` |
| **#74** | Şüpheli etkinlik uyarıları (4 kural) | ✅ | `/internal/admin/sinyaller`, `GET /auth/admin/uyarilar`, `.../karar` |
| **#75** | Sistem sağlığı + DLQ + mobil 4 ekran | ✅ | `shared/dlq.py`, `GET /auth/admin/sistem`, `/dlq/*`; mobil `Admin*Screen.kt` |

### Uyarı kuralları (eşikler `services/auth/config.py`)

1. **Yıldız bombardımanı:** 24 saatte ≤1 yıldız ≥ 10 **ve** önceki 30 günün günlük ortalamasının ≥ 3 katı
   (iki koşul birlikte: hep düşük puan alan işletme doğal olarak yakalanmasın).
2. **Çok şikâyet alan kişi:** 7 günde içeriklerine ≥ 3 şikâyet (yorum + yemek yorumu + mesaj toplamı).
3. **Aynı IP'den çok hesap:** 24 saatte aynı IP özetinden ≥ 3 kayıt.
4. **Çekilişte aynı ağ:** açık bir çekilişte aynı IP özetine sahip ≥ 2 katılımcı.

### Mobil (Figma seçimi)

Kullanıcılar **B** (bilgi yoğun, 244:68 + detay 244:145) · İstatistik **B** (245:26) ·
Uyarılar **B** (246:38) · Sistem **C** (sekmeli, 247:130; sekme içerikleri B bileşenleri).
Boş durumlar: 244:242 · 245:172 (kısmi veri) · 246:146 · 247:184.
Tasarıma göre backend'e eklenenler: liste satırında yorum/şikâyet sayısı (toplu iç uç),
filtre çipleri (askıda/şikâyetli/işletme), detayda uyarı sayısı, açık çekiliş katılım sayısı.

---

## Bitti ölçütü

- [x] pytest: 5 yeni dosya (askıya alma, denetim, istatistik, uyarılar, sistem) + tam paket yeşil
- [x] Askı: login 403 (sebep+tarih), eldeki access token 403, refresh 401, geri açınca giriş olur
- [x] Mobil `assembleDebug` BUILD SUCCESSFUL, 0 `e:`
- [ ] Canlı: migration uygulandı, admin hesabıyla 4 ekran denendi, demo kullanıcı askıya alınıp geri açıldı

## Canlıya çıkış notları

- `auth_db` migration'ı (`20260925120000_admin_paneli.sql`) — yalnız ekleme (tablo/kolon/indeks), geri alınabilir.
- Render `lezzet-auth`: `GOMULU_WORKERLAR=mail,audit` ve servis adresleri `render.yaml`'da.
  `IP_HASH_SECRET` boş kalabilir (JWT sırrından türer); ayrı sır daha iyi — Render panelinden girilir.
