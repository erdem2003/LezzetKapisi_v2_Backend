# Faz 5 — Yönetim (Admin)

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz4.md`
> **Durum ve mimari kararlar:** `DURUM.md`
>
> Faz 4 "jüri görmez ama sorar" kanıtıdır; bu faz **rol bazlı gerçek bir özellik** — admin
> oturum açınca uygulamanın farklı bir yerine düşer, farklı bir ekran seti görür. #41'i
> (Prometheus+Grafana) nihayet **tüketen** taraf burada.
>
> **Devir:** `backend-mikroservis` + `mobil-compose` (#52, #53) · `dagitim-devops` (#41, #54, #55).
> **Durum:** **2/4 ✅ + 1/4 🔄** (#52, #53 bitti · #41 ✅ · #54 kısmen: rol/routing/Grafana-chrome
> çalışıyor, panel grid'i WebView'de render olmuyor — kullanıcıyla birlikte kapsam dışına alındı) ·
> **Son güncelleme:** 2026-09-17

---

## Neden yeni servis değil

Kullanıcı admin isteğini üç parçaya ayırdı: rol yönlendirmesi, gözlemlenebilirlik paneli,
bildirim yayını. Üçü de **var olan parçaların üstüne oturuyor** — hiçbiri yeni bir servis ya da
yeni bir DB gerektirmiyor:

| İstenen | Var olan parça | Neden yeter |
|---------|-----------------|--------------|
| Admin'e özel sayfa | Mobil `GateViewModel` zaten `role == "business"` diye dallanıyor | Üçüncü dal eklemek, ikiliyi üçe çıkarmak |
| Bildirim yayını (tüm/user/business) | `stream:push` + push_worker (**#13**) + kampanya yayınının fan-out döngüsü | Aynı desen, farklı hedef listesi |
| Observability paneli | **#41** Prometheus+Grafana (✅ tamamlandı) | Grafana zaten web arayüzü — mobil onu gösterir, yeniden yazmaz |

**Tek gerçek yeni şey:** `credentials.role`'e üçüncü bir değer (`admin`) ve gateway'in bunu
JWT'den okuyup uçları koruması. Bunun dışında her şey **kompozisyon**.

---

## Fazın maddeleri

| Sıra | # | Madde | Maliyet | Durum | Bağımlılık |
|------|---|-------|---------|-------|------------|
| 1 | **#52** | Admin rolü (migration + JWT + gateway + mobil dal) | 🟢 | ✅ | — |
| 2 | **#53** | Admin bildirim yayını (tüm / yalnız user / yalnız business) | 🟢 | ✅ | #52, #13'ün deseni |
| 3 | **#41** | Prometheus + Grafana *(Faz 4'ten devralındı)* | 🟡 | ✅ | — |
| 4 | **#54** | Admin gözlemlenebilirlik paneli (mobil) | 🟡 | 🔄 | #52, #41 ✅ |
| 5 | **#55** | Dağıtık iz (OpenTelemetry + Jaeger/Tempo) | 🔴 | ⏸ | #41'den ayrı — bkz. not |

```
#52 (admin rolü) ──┬──→ #53 (bildirim yayını)
                   └──→ #41 (Prometheus+Grafana) ──→ #54 (mobil panel) ──→ #55 (iz, opsiyonel)
```

**Sadece ikisi yapılabilecekse:** **#52 → #53.** Rol yönlendirmesi + bildirim yayını, gösterişli
panel olmadan bile "admin özelliği var" cevabını verir. #54 (görsel panel) demoda etkileyici
ama #41 bitmeden başlanamaz.

---

## #52 — Admin rolü 🟢 ✅

**Backend:**
- Yeni migration: `services/auth/migrations/`'a `ALTER TABLE credentials DROP CONSTRAINT
  credentials_role_check, ADD CONSTRAINT credentials_role_check CHECK (role = ANY
  (ARRAY['user','business','admin']))`. Mevcut migration dosyası **değiştirilmez** — dbmate
  geriye dönük migration'ları asla değiştirmez, yenisi eklenir.
- Admin hesabı **kayıt ekranından açılmaz** (`/auth/register` rol parametresi admin'i kabul
  etmez — body validasyonunda beyaz liste `user`/`business`). Seed script ya da elle
  `UPDATE credentials SET role='admin' WHERE email=...` ile açılır.
- JWT `role` claim'i zaten üretiliyor (`security.py` — business/user ayrımı için var); admin
  değeri de aynı alandan geçer, ek claim gerekmez.
- Gateway: admin'e özel uçlar (`/auth/admin/*`, ileride `/admin/*`) `role=admin` kontrolü yapan
  bir dependency ile korunur — business/user ayrımında zaten var olan yetkilendirme deseninin
  üçüncü kolu, yeni bir mekanizma değil.

**Mobil:**
- `GateViewModel.kt:47` — `if (role == "business") {...} else {...}` → `when (role) {
  "business" -> ...; "admin" -> navigate(Routes.ADMIN_HOME); else -> ... }`.
- Yeni `Routes.ADMIN_HOME` + `AdminHomeScreen` — tema cascade zaten hazır
  (`MaterialTheme.colorScheme.*`), yeni bir tasarım sistemi gerekmez.
- **Kayıt ekranında admin seçeneği YOK** — yalnızca `Kullanıcı`/`İşletme` rol kartları kalır
  (bkz. `lezzet-20tema.html#balikpazari` Kayıt ekranı, zaten bu şekilde).

**Bitti sayılma ölçütü.** `role='admin'` credential ile giriş yapan hesap `AdminHomeScreen`'e
düşüyor; aynı JWT ile `/auth/admin/*` dışındaki normal uçlara erişim **kısıtlanmıyor** (admin
aynı zamanda sistemi test edebilmeli); admin olmayan bir JWT ile admin ucuna istek 403 dönüyor.

**Sonuç (2026-09-17).** Uçtan uca doğrulandı: migration `20260917090000_add_admin_role.sql`
uygulandı · `services/auth/routers/admin.py` (`GET /auth/admin/ping`, `require_role("admin")`,
sıfır yeni yetkilendirme mekanizması — `shared/auth_dep.py`'deki genel dependency) · gateway
**hiç değişmedi** (`/auth/` prefix'i zaten `/auth/admin/*`'i kapsıyor, `internal` regex'i
`admin`'i yakalamıyor) · gerçek testler: admin token → `{"status":"ok"}` · tokensız → 401 ·
business token → 403 · admin token `/auth/logout-all`'da → 200 (kısıtlanmamış). Mobil:
`GateViewModel` üçüncü dal + `Routes.ADMIN_HOME` + `AdminHomeScreen` (placeholder, #54'ü
bekliyor) + `PROTECTED_ROUTES`'a eklendi → çıkış yapınca global `isLoggedIn` gözlemcisi
otomatik login'e döndürüyor (yeni kod gerekmedi, var olan mekanizma). Emülatörde canlı
doğrulandı: admin girişi → Yönetim ekranı → Çıkış Yap → Login. `BUILD SUCCESSFUL`, 0 hata.

---

## #53 — Admin bildirim yayını 🟢 ⬜

Hedef seçimi: **Tümü** · **Yalnız kullanıcılar** · **Yalnız işletmeler**. `auth_db.credentials`
zaten `role` sütununa sahip — filtre orada.

```python
# services/auth/routers/admin.py (yeni, taslak)
async def broadcast(hedef: Literal["all", "user", "business"], baslik: str, metin: str):
    alicilar = await credentials_repo.list_ids_by_role(hedef)   # role='all' → filtresiz
    for alici in alicilar:
        await event_bus.publish(event_bus.STREAM_PUSH, {
            "type": event_bus.EVENT_PUSH_ADMIN_DUYURU,
            "recipient_id": str(alici), "title": baslik, "body": metin,
        })
```

`push_worker/worker.py`'nin `SABLONLAR` sözlüğüne (satır 50-83) tek satır eklenir:
`EVENT_PUSH_ADMIN_DUYURU: ("Duyuru", "Yönetimden yeni bir duyuru var.")`. Worker'ın kendisi
**değişmez** — #13'ün "yeni iş türü = ~40 satır değil, birkaç satır" iddiasının ikinci kanıtı.

⚠️ **Ölçek uyarısı:** binlerce kullanıcıya tek istekte döngüyle `publish` çağırmak, çok büyük
kullanıcı tabanında yavaş olur (her `publish` bir Redis round-trip). Bu ölçekte (bitirme projesi,
muhtemelen yüzlerce test hesabı) sorun değil; gerçek üretimde `XADD` toplu (pipeline) yapılırdı.
Bunu **bilerek** basit bıraktığını rapora yaz — erken optimizasyon değil, doğru optimizasyon
sırası.

**Bitti sayılma ölçütü.** Admin panelinden "Tümü" seçilip duyuru gönderildiğinde hem bir user hem
bir business hesabı cihazında bildirim alıyor; "Yalnız işletmeler" seçilince user hesabı **hiç**
almıyor.

**Sonuç (2026-09-17).** Uçtan uca doğrulandı. Backend: `event_bus.EVENT_PUSH_ADMIN_DUYURU` ·
`credentials_repo.list_ids_by_role` (admin kendi kendine dahil edilmiyor) ·
`POST /auth/admin/broadcast` (`require_role("admin")`) · push_worker `SABLONLAR`'a tek satır.
curl testleri: `hedef=all` → 9 alıcı, `hedef=user` → 2, `hedef=business` → 7 (2+7=9, filtre
doğru) · rolsüz istek → 403. Mobil: `AdminHomeViewModel` form state'i + `AdminHomeScreen`'de
hedef `FilterChip` satırı (ice-blue seçili, mor yok — cascade burada da doğrulandı) +
`LabeledTextField` (başlık/metin) + `PrimaryButton` (boşken disabled). Emülatörde canlı
gönderim yapıldı: form dolduruldu → Gönder → push_worker logunda gerçek zamanlı 9 event
`tur=push.admin_duyuru` ile işlendi (cihaz kaydı olmayan hesaplarda sessizce atlandı — beklenen
davranış). `BUILD SUCCESSFUL`, 0 hata.

---

## #54 — Admin gözlemlenebilirlik paneli 🟡 🔄

**#41 tamamlandı (2026-09-17) — bu maddenin ön koşulu karşılandı, artık başlanabilir.**

**Seçenek A (önerilen, 🟢 içinde, ALT YAPISI HAZIR):** Mobil admin ekranı Grafana panosunu
`WebView` ile gömer. `gateway/nginx.conf`'ta `/admin/grafana/` reverse-proxy path'i **zaten
eklendi** (#41'in bir parçası olarak) — Grafana `GF_SERVER_SERVE_FROM_SUB_PATH` ile aynı
path'ten çalışacak şekilde yapılandırıldı ve `curl localhost:8080/admin/grafana/login` → 200
ile doğrulandı. Kalan iş **yalnızca mobil tarafta**: admin girişinden sonra bu adresi bir
`WebView`'a vermek. ⚠️ Grafana şu an `GF_AUTH_ANONYMOUS` ile salt-okunur açık (bilinçli sınır,
`faz4.md` #41 sonuç notunda gerekçesiyle yazılı) — gerçek "yalnız admin görsün" kısıtı bu
maddede mobilin JWT kontrolünden SONRA `WebView`'ı açmasıyla sağlanmalı; nginx katmanı JWT
doğrulamıyor. Sıfır yeni backend kodu.

**Seçenek B (🟡, daha "native" ama pahalı):** Gateway'de `/admin/metrics-ozet` ucu Prometheus'un
HTTP API'sini (`/api/v1/query`) sorgulayıp birkaç sayıyı (kuyruk derinliği `XLEN stream:*`, p95,
aktif worker sayısı) JSON döndürür; mobil bunu native Compose kartlarıyla çizer (mevcut
`FazBilesenleri.kt` / `DesignSystem.kt` bileşenleriyle, tema cascade otomatik gelir).

Bitirme sunumu için **A yeterli**; B yalnızca vakit kalırsa ve "tamamen native görünsün"
isteniyorsa.

**Bitti sayılma ölçütü.** Admin girişinde bir ekranda kuyruk derinliği ve istek gecikmesi
görünüyor; 1000 event bırakıldığında (yük testi #40'taki gibi) panoda tepe ve düşüş **canlı
izlenebiliyor**.

**Sonuç (2026-09-17) — kısmen bitti, bilinçli sınırla bırakıldı.** Mobil tarafta
`AdminMetricsScreen.kt` (WebView) + `AdminHomeScreen`'e giriş kartı eklendi, `Routes.ADMIN_METRICS`
+ `PROTECTED_ROUTES` kaydı yapıldı. Yol boyunca üç GERÇEK sorun bulunup düzeltildi:

1. **ngrok ücretsiz plan interstitial'ı** — yerel geliştirmede backend ngrok üzerinden servis
   ediliyor; ngrok tarayıcı User-Agent'ı gören HER isteğe (ana sayfa + Grafana'nın çektiği
   onlarca JS/CSS/API alt isteği) ayrı ayrı HTML ara-uyarı sayfası veriyordu → JS dosyaları
   "Unexpected token '<'" ile kırılıyordu. `loadUrl`'e header eklemek yalnız İLK isteğe işliyor,
   yetmedi. **Kalıcı çözüm:** `settings.userAgentString`'i özel bir değere sabitledik — ngrok
   bunu "tarayıcı" saymayıp interstitial'ı hiç göstermiyor (tıpkı Retrofit/okhttp'nin API
   çağrılarında hiç görmediği gibi). **Üretimde (GKE, kendi domain, ngrok yok) bu satır
   zararsızdır**, yalnız yerel geliştirmeye özgü bir sorunu çözüyor.
2. **Grafana "Home" dashboard'ı tanımlı değildi** → `/admin/grafana/` doğrudan "Dashboard
   failed to load" veriyordu. Çözüm: mobil doğrudan `#41`'in tek dashboard'ının URL'ine
   (`/d/lezzet-kapisi-genel/...`) gidiyor — zaten tek dashboard olduğu için ekstra tıklamayı da
   ortadan kaldırdı.
3. **WebView viewport'u** — `useWideViewPort` + `loadWithOverviewMode` olmadan sayfa masaüstü
   genişliği varsayıp yanlış ölçekleniyordu; eklendikten sonra Grafana'nın üst chrome'u (logo,
   arama, breadcrumb, zaman aralığı seçici) doğru boyutta ve doğru dashboard'da (`Lezzet Kapısı`
   breadcrumb'ı) render olduğu doğrulandı.

⚠️ **Açık kalan sorun:** yukarıdaki üçü düzeltildikten sonra Grafana chrome'u (nav bar, zaman
seçici, breadcrumb) WebView'de doğru render oluyor ve hiçbir konsol hatası yok — ama panel
grid'inin kendisi (asıl grafikler) **boş kalıyor**. Backend tarafı sağlıklı olduğu bağımsız
olarak doğrulandı: Prometheus `/api/v1/targets` → 10/10 target `up` (8 FastAPI servisi +
prometheus + queue-exporter), `curl .../api/dashboards/uid/lezzet-kapisi-genel` → 200 gerçek
JSON. Yani veri var, routing doğru — sorun Grafana'nın yeni "scenes" tabanlı panel motorunun
WebView'e özgü bir viewport/ResizeObserver davranışı gibi görünüyor (kullanıcıyla birlikte
karar verildi: **kapsam dışına alındı**, daha fazla debug saatler sürebilirdi ve #41'in asıl
kanıtı zaten sağlandı — Grafana masaüstü tarayıcıdan `http://localhost:3000` ya da
`/admin/grafana/` ile sorunsuz açılıyor, demo için o kullanılabilir).

**Kod durumu:** `AdminMetricsScreen.kt` derleniyor (`BUILD SUCCESSFUL`, 0 hata), rol
yönlendirmesi + Grafana chrome'u çalışıyor — yalnızca panel-render kısmı eksik. Madde bilerek
**✅ değil 🔄** bırakıldı; panel render sorunu çözülürse ya da B seçeneğine (native Compose
özet) geçilirse tamamlanmış sayılır.

---

## #55 — Dağıtık iz (OpenTelemetry) 🔴 ⏸

Kullanıcı "opentelemetry" dedi ama bu **#41'den farklı bir sorunu** çözer: Prometheus "şu an
kaç istek/saniye, kuyruk ne kadar dolu" (metrik); OpenTelemetry "bu tek istek 5 servisten
geçerken hangi adımda kaç ms harcadı" (iz/trace). İkisi birbirinin yerine geçmez.

**Neden Faz 5'in geri kalanından ayrı:** #41 `prometheus-fastapi-instrumentator` ile **tek
satırda** her servise eklenir. OTel ise **8 servisin hepsine** trace context propagation
(gateway'den gelen `traceparent` header'ının her internal çağrıda taşınması) + bir toplayıcı
(Jaeger ya da Grafana Tempo) + görselleştirme ister. Üç kapıdan Görünürlük ve Kimlik güçlü
geçer (jüri sorar, mühendislik vitrini kimliğine tam oturur) ama Oturma zayıf: mevcut
mimariye "tak-çalıştır" değil, her serviste küçük bir değişiklik ister.

**Öneri:** #41 + #54 bitmeden #55'e başlanmaz. Vakit kalırsa jüri etkisi #41'den bile yüksek
olabilir ("dağıtık iz" bitirme projelerinde nadiren gösterilir) ama kritik yolu geciktirme riski
gerçek — dürüstçe ⏸ işaretlendi.

**Bitti sayılma ölçütü (ileride alınırsa).** Bir `/businesses/curated` isteği gateway'den
business → menu servislerine geçerken tek bir trace ID altında Jaeger/Tempo'da uçtan uca
görünüyor; her adımın süresi ayrı ayrı okunabiliyor.

---

## Faz bitişi

Maddeler ✅ olduğunda `hafiza-senkron` skill'i ile:

1. `RAKIP_ANALIZI.md` §2 panosunda Faz 5 satırları ✅ yapılır.
2. `veri_modeli.md`'ye `credentials.role` üçüncü değeri (`admin`) eklenir.
3. `ozetler/faz5-ozet.html` üretilir — şartname `RAKIP_ANALIZI.md` §6. Faz 5 için özellikle:
   admin rol akışının ekran görüntüsü · bildirim yayını demosu (bir user + bir business hesabı
   aynı anda bildirim alırken) · Grafana panosu ekran görüntüsü (kuyruk derinliği + p95).
