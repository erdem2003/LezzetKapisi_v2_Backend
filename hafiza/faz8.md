# Faz 8 — Message Service: Arkadaşlık + Gerçek Zamanlı Sohbet

> **Merkez pano:** `RAKIP_ANALIZI.md` · **Önceki faz:** `faz7.md`
>
> Kullanıcı yeni bir mikroservis istedi: arkadaşlık, özel mesajlaşma, işletmeyle
> yazışma, WebSocket + Redis Pub/Sub, ConnectionManager, çevrimdışı kayıpsızlık,
> arkadaş puanlarının sosyal keşifte görünmesi ve K8s'te çok replica.
> Dört ek öneri sunuldu, **dördü de kabul edildi**: okundu/yazıyor göstergesi,
> sohbette işletme/yemek kartı paylaşma, arkadaş aktivite akışı, engelleme + mesaj
> şikâyeti. Kullanıcı engelleme konusunda kendi kuralını koydu (aşağıda).
>
> **Devir:** `backend-mikroservis` (F1–F7, F9) + mobil (F8, ayrı depo).
> **Durum:** **#63–#70 ✅** (Render 1 örnek; çok kopya yerelde ölçüldü)
> **Son güncelleme:** 2026-09-25

---

## Verilen kararlar

| Konu | Karar | Gerekçe |
|------|-------|---------|
| Arkadaş bulma | Kullanıcı adıyla arama (`/user-api/users/search`) | En tanıdık yol; `username_lower` indeksi zaten var |
| İşletme sohbeti | **Yalnız kullanıcı başlatır** | İşletmenin ilk mesajı atması istenmeyen mesaj kapısı açardı |
| Kullanıcılar arası engelleme | **YOK** → arkadaşlıktan çıkarma + **sessiz istek filtresi** | Kullanıcının kendi önerisi; "engellendin" bilgisi kimseye sızmaz |
| İşletme engelleme | VAR (`business_blocks`) | İşletmeye herkes yazabiliyor, korunması gereken taraf o |
| Gerçek zamanlı | WebSocket; canlıda ayrı Render adresi | Vercel rewrite'ları WS taşımaz |
| Hesap silme (KVKK) | Mesaj metni kalır, kimlik anonimleşir | Karşı tarafın sohbet geçmişi delik deşik olmasın |
| Bildirim | Yeni mesaj + arkadaşlık isteği push | `stream:push` + push_worker zaten var |

---

## Fazın maddeleri

| Sıra | # | Madde | Maliyet | Durum | Bağımlılık |
|------|---|-------|---------|-------|------------|
| 1 | **#63** | Arkadaşlık sistemi (istek/kabul/çıkarma + sessiz filtre) | 🟡 | ✅ | user arama ucu |
| 2 | **#64** | Özel mesajlaşma + işletme sohbeti + mesajlaşma anahtarı | 🟡 | ✅ | #63 |
| 3 | **#65** | Gerçek zamanlı katman (WS + ConnectionManager + Pub/Sub) | 🔴 | ✅ | #64 |
| 4 | **#66** | Bildirim + KVKK (anonimleştirme) | 🟢 | ✅ | #64, push_worker (#13) |
| 5 | **#67** | Moderasyon (işletme engelleme + mesaj şikâyeti) | 🟢 | ✅ | #64 |
| 6 | **#68** | Sosyal keşif (arkadaş puanı + aktivite akışı) | 🟡 | ✅ | #63, business_stars |
| 7 | **#69** | Mobil ekranlar (Compose) | 🔴 | ✅ | #63–#68 |
| 8 | **#70** | Dağıtım (compose · Render · K8s) + ölçüm | 🟡 | ✅ | hepsi |

🟢 ucuz · 🟡 orta · 🔴 pahalı — ✅ bitti · 🟠 kısmen · ⬜ başlanmadı

---

## Mimari — neden böyle

**Yeni servis, yeni veritabanı.** `services/message/` + `message_db`. Sohbet verisi
kullanıcıyla değil KONUŞMAYLA birlikte okunuyor; user_db'ye koymak her sohbet
listesini kullanıcı profiliyle aynı tabloya bağlardı.

**Durum tutan ilk servis, ama paylaşılan durum yok.** WebSocket bağlantısı belirli bir
süreçte yaşar (`realtime/manager.py`). Küme geneli bir "kim çevrimiçi" defteri
TUTULMUYOR — bağlantı koptuğunda o kaydı silecek kimse olmayabilir. Bunun yerine:
mesaj PostgreSQL'e yazılır → `ws:user:{id}` kanalına duyurulur → o kullanıcıyı hangi
replica tutuyorsa duyuruyu alır ve soketine yazar. Sticky session gerekmez.

**Pub/Sub, Streams DEĞİL.** `shared/event_bus.py` iş kuyruğudur: oradaki mesaj
kaybolamaz. WebSocket duyurusu kaybolabilir, çünkü gerçek kayıt veritabanındadır.
Kayıp olamayacak şey kuyruğa, kaybolabilecek şey Pub/Sub'a.

**Çift teslim tuzağı.** Duyuruyu yayınlayan süreç, kendi abone olduğu kanaldan onu
geri alır. Her duyuruya süreç damgası (`_kaynak`) konur; kendi damgamızı taşıyan
duyuru ikinci kez teslim edilmez (`routers/ws.py`).

**Cross-DB JOIN yok, id listesi var.** "Arkadaşlarının puanı" için: message servisi
`internal/friends/{id}` ile id listesi verir, business servisi kendi `business_stars`
tablosunu `= ANY($1)` ile sorgular. Menu servisinin business id listesi taşıma
deseninin aynısı.

---

## #63 — Arkadaşlık 🟡 ✅

**Ne:** kullanıcı adıyla arama → istek → kabul/ret → arkadaş listesi → çıkarma.

**Tablolar:** `friend_requests` (kısmi UNIQUE: aynı anda tek bekleyen istek),
`friendships` (çift DAİMA sıralı: `user_low < user_high` → tek satır, tek doğruluk),
`ignored_requesters` (sessiz filtre).

**Sessiz filtre — ürünün en ince kuralı.** Arkadaşlıktan çıkarılan kişi yeniden istek
gönderebilir ve **201 alır**; istek veritabanına yazılır ama alıcının "gelen istekler"
listesinde GÖRÜNMEZ. İki şeyi birden korur: taciz kapısı kapalı, "engellendin" bilgisi
sızmıyor. Kullanıcı isterse filtreyi kaldırır (`DELETE /friends/filtre/{id}`).

**Karşılıklı istek:** iki kişi aynı anda istek gönderirse ikinci istek, birincisini
KABUL eder — "iki bekleyen istek" tuhaflığı oluşmaz.

**Bitti sayılma ölçütü:** 20 test yeşil; sessiz filtre testi "istek yazıldı ama listede
yok" diyor; `internal/friends` tokensiz 403.

## #64 — Mesajlaşma 🟡 ✅

**Ne:** `conversations` (dm + business tek tabloda, kısmi UNIQUE indekslerle),
`messages` (text / business_card / menu_card), `conversation_reads` (okunmamış sayısı).

**Kurallar:** dm için arkadaşlık şart; arkadaşlık bozulunca geçmiş OKUNUR ama yeni
mesaj 403. İşletme sohbetini yalnız kullanıcı açar; işletme `messaging_enabled = false`
ile tamamen kapatabilir (business_db'ye yeni kolon, `PATCH /businesses/{id}`).
Mesajlaşma ayarı message servisine `internal/businesses/{id}/messaging` ucundan gelir
ve 60 sn önbelleklenir; business düşerse yeni sohbet açılmaz (**503, açıkça**) ama
kullanıcılar arası mesajlaşma etkilenmez.

**Sayfalama imleçli:** `?before=` geçmişe, `?after=` yeniden bağlanınca farka. OFFSET
yok — akan bir listede OFFSET kayar.

**Bitti sayılma ölçütü:** 21 test yeşil; kapalı işletmeye mesaj 403; sohbetin tarafı
olmayan için **404** (403 değil: "burada bir sohbet var" bilgisi bile verilmez).

## #65 — Gerçek zamanlı 🔴 ✅

**Uç:** `GET /message-api/ws`. Token **`Sec-WebSocket-Protocol: bearer, <token>`**
başlığında; query string'e yazılmaz (URL'ler loglara düşer).

**Olaylar:** `message.new`, `message.read`, `typing`, `friend.request`, `friend.accepted`.
`typing` veritabanına yazılmaz. **Mesaj WebSocket'ten GÖNDERİLMEZ** — yazma yolu tek:
REST. Aksi hâlde hız sınırı, engel kontrolü ve kalıcılık iki yerde kopyalanırdı.

**Kayıpsızlık:** bağlantı koptuğunda hiçbir şey birikmez; istemci
`?after=<son_gördüğüm>` ile farkı çeker. Testte 20 mesaj çevrimdışı gönderildi,
20'si de eksiksiz ve tekrarsız geldi.

**Bitti sayılma ölçütü:** 7 test yeşil (soket teslimi, çift tik, bağlı alıcıya push
gönderilmemesi, kayıpsızlık, kendi duyurusunu elemek, çok cihaz).

## #66 — Bildirim + KVKK 🟢 ✅

`EVENT_PUSH_NEW_MESSAGE` / `EVENT_PUSH_FRIEND_REQUEST` / `EVENT_PUSH_FRIEND_ACCEPTED`
(`shared/event_bus.py` + push_worker şablonları). **Alıcı bu süreçte bağlıysa push
gönderilmez** — ekranda zaten görüyor.

KVKK: Account Worker'a beşinci uç eklendi
(`DELETE /message-api/internal/accounts/{sub_id}`). Arkadaşlık, istek ve filtre
kayıtları silinir; mesaj METNİ kalır, `sender_anonymized = true` olur.

## #67 — Moderasyon 🟢 ✅

İşletme engelleme (`/business/blocks`), mesaj şikâyeti (`/messages/{id}/report`),
admin kuyruğu (`/admin/message-reports`, role=admin) ve internal ikizi.
`removed` kararı mesaj SATIRINI silmez, metnini kaldırır — karar denetlenebilir kalsın.

## #68 — Sosyal keşif 🟡 ✅

`GET /business-api/businesses/{id}/friend-stars` ve `GET /business-api/social/friend-activity`.
Arkadaş id'leri message servisinden gelir; **fail-soft**: message erişilemezse uç 200
döner ve rozet çizilmez (sosyal süs yüzünden işletme sayfası düşmez).

## #69 — Mobil ✅ (2026-09-25)

Retrofit arayüzü + OkHttp WebSocket istemcisi (üstel geri çekilme), ekranlar:
Arkadaşlar · Sohbetler · Sohbet (okundu çift tik, "yazıyor…", kart paylaşma) ·
işletme panelinde Mesajlar + mesajlaşma anahtarı · işletme sayfasında "Mesaj gönder" ·
arkadaş puanı rozeti · arkadaş aktivite şeridi.
**Ekran tasarımı kuralı:** önce Figma'da 3 alternatif, kullanıcı seçer.

**Tasarım seçimi:** Figma'da (`xy3LkScXtPdiy2ChxXIbcA`) üç ekranın üçer alternatifi +
boş durumları çizildi; kullanıcı **üçünde de B (bilgi yoğun)** seçti. Mesajlaşma anahtarı
için ayrı çerçeveler (`mesaj-isletme-mesajlar-acik/kapali`, `mesaj-sohbet-B-kapali`) çizildi;
anahtarın yeri kullanıcı kararı: **işletme paneli → Mesajlar ekranının tepesi**.

**Uçtan uca doğrulama (yerel compose + Pixel emülatörü, iki hesap + işletme):** kullanıcı
arama · istek/kabul (ekran açıkken **canlı** geldi) · DM · işletme sohbeti · kart paylaşımı
("+" → işletme ara → `business_card`; karta dokununca işletme sayfası) · "yazıyor…" ·
yeni mesajın ekran yenilenmeden düşmesi · okundu tiki (canlı + sohbet yeniden açılınca) ·
işletme engelle/kaldır (engelliyken kullanıcı 403) · mesajlaşma kapat (kullanıcıda kilitli
giriş, işletmede soluk "geçmiş sohbetler") · çıkışta soketin kapanması. Her ekran ilgili
Figma çerçevesiyle yan yana karşılaştırıldı.

**Test turunda bulunan ve düzeltilen hatalar** (hepsi "kod yazıldı ama hiç çalıştırılmadı"
sınıfından — testsiz kalsaydı canlıda çıkardı):

| # | Hata | Etki | Düzeltme |
|---|------|------|----------|
| 1 | `update_business` SQL'i `$16 messaging_enabled` yazıyordu ama fonksiyon parametreyi almıyordu | Anahtar **500** — işletme mesajlaşmayı hiç kapatamıyordu | Parametre + argüman; `test_isletme_mesajlasmayi_kapatip_acabilir` |
| 2 | Mobilde `MessageSocket.baglan()` **hiçbir yerden çağrılmıyordu** | Canlı mesaj / yazıyor / okundu **hiç çalışmıyordu** | `LezzetApp`: soket oturuma bağlı (token akışı → bağlan / yenile / kapat); eski soketin geç kapanışı yenisini ezmesin diye kimlik kontrolü |
| 3 | `messagingEnabled` DTO'da yanlış sınıfa (`BusinessCreateRequest`) eklenmişti | Derleme kırılıyordu | `BusinessResponse`'a taşındı |
| 4 | Boş sohbette `fillMaxSize` giriş çubuğunu ekran dışına itiyordu | **İlk mesaj yazılamıyordu** | `weight(1f)`; Figma'daki "Bu akşam yer var mı?" çipi eklendi |
| 5 | İşletme sohbeti açınca başlık işletmenin kendi adını çözmeye çalışıyordu | Başlıkta "İşletme" | `other_id` bakana göre değişir: işletme görüyorsa kullanıcı çözülür |
| 6 | Arkadaşlar ekranına yalnız "hiç sohbet yok" boş durumundan gidiliyordu | İlk sohbetten sonra arkadaş eklenemiyordu | Sohbetler başlığına kalıcı düğme |
| 7 | "+" düğmesi boştu; işletme engelleme ve admin mesaj şikâyeti ekranı yoktu | Kart paylaşma / #67 mobilde erişilemezdi | Kart arama penceresi · sohbet başlığında Engelle · admin kuyruğunda "Mesaj" kartları |
| 8 | Okundu imleci yalnız canlı olayla geliyordu | Sohbet yeniden açılınca okunmuş mesaj soluk tik | `ConversationOut.other_last_read_at` (+ test) |
| 9 | Arkadaşlar VM `friend_request` olayını dinlemiyordu | Gelen istek ekranı yenilemeden görünmüyordu | WS olayına abone |

**Bilerek yapılmayanlar / sapmalar:**
- **Keşfet'te ayrı "arkadaş aktivite şeridi" yok** — aktivite, Arkadaşlar ekranında her
  arkadaşın satırında gösteriliyor (Figma B'nin kendisi böyle). Ayrı şerit istenirse #68 ucu hazır.
- **Mesajlaşma kapatma en geç 60 sn'de etkili** — message servisi işletme ayarını
  `MESSAGE_BUSINESS_SETTING_TTL` kadar önbellekliyor (tasarım kararı; her mesajda business'a
  sorulmasın). Test turunda gözlendi, kabul edildi.
- ~~**Push bildirimi mobilde alınmıyor**~~ → **2026-09-25'te kapandı**, aşağıdaki "Push bildirimi" bölümü.
- **Yazı tipi Nunito değil** — uygulamanın hiçbir ekranında gömülü Nunito yok; mesajlaşma
  ekranları da sistem yazı tipinde. Tüm uygulamaya birlikte eklenmeli.
- Yan bulgu: işletme araması "izmit" ile "İzmit"i bulmuyor (Türkçe İ/i küçültme). Mesajlaşmadan
  bağımsız, ayrı madde.

## Push bildirimi — mobil alıcı (2026-09-25) ✅

Backend #13'ten beri hazırdı (`auth_db.device_tokens`, `POST/DELETE /auth/device-token`,
push worker FCM HTTP v1 + ölü jeton temizliği); mobilde Firebase SDK'sı hiç yoktu.

**Kullanıcının sorusu — "FCM jetonunu kalıcı tutmalı mıyım?"** Evet, SUNUCUDA (zaten tutuluyor):
gönderen taraf telefonu yalnız jetondan bulur. İnce ayar: jeton hesaba değil **cihaz
kurulumuna** aittir (bir hesap = birden çok satır; PK jeton olduğu için aynı telefonda hesap
değişince satır yeni hesaba geçer), **değişebilir** (`onNewToken` → yeniden kayıt), **çıkışta
silinir** (telefonu devralan eski hesabın mesajlarını görmesin). Telefonda ayrıca saklanmaz;
FCM SDK kendisi saklar.

**Yapılanlar:**
- Mobil: `firebase-messaging` (BOM) + google-services eklentisi · `push/LezzetMessagingService`
  (önde gelen bildirim; aynı sohbet açıksa bastırır) · `BildirimKanallari` (`mesajlar` yüksek
  önem / `genel`) · girişte jeton kaydı, çıkışta silme (`AuthRepository.logout`, oturum
  silinmeden ÖNCE) · Android 13+ izni ana ekrana ilk varışta · bildirime dokununca
  `BekleyenBildirim` → NavHost → ilgili sohbet / Arkadaşlar (`MainActivity` singleTop + onNewIntent).
- Backend: bildirim başlığı gönderenin adı (`services/message/user_client.py`, mevcut
  `/user-api/internal/users/batch` ucu, 10 dk önbellek; işletmeyse işletme adı) · data'ya
  `kind` · kart mesajında "İşletme kartı paylaştı: X" · arkadaşlık bildirimlerinde
  "eylul_mesaj sana arkadaşlık isteği gönderdi." · FCM gövdesine `android.notification.channel_id`.
- WebSocket artık yalnız uygulama **öndeyken** açık (ActivityLifecycleCallbacks) — pil.

**Karar değişikliği (kullanıcı onayıyla):** önceki kural "alıcı WebSocket'le bağlıysa push
gönderme" idi. Bağlı olmak o sohbeti görmek demek değil — uygulama açıkken başka ekrandaki
kullanıcı bildirimi kaçırıyordu; çok replica'da sunucu bağlılığı zaten yalnız kendi sürecinde
biliyordu. Artık push **her mesajda** gider; "gürültü mü?" kararını ekranı bilen mobil verir
(aynı sohbet açıksa bastırır). `test_bagli_aliciya_da_push_gider` kuralı sabitliyor.

**Emülatörde doğrulandı (Google Play imajı, yerel compose, gerçek FCM):** giriş → jeton satırı ·
arka planda "burak_mesaj / mesaj" bildirimi (`mesajlar` kanalı, önem 4) → dokununca sohbet ·
aynı sohbet açıkken bildirim YOK (mesaj canlı düştü) · Keşfet'teyken bildirim VAR → dokununca
sohbet · arkadaşlık isteği bildirimi → Arkadaşlar · çıkışta jeton satırı silindi.

**Canlıda:** push worker lezzet-business sürecinde gömülü; FCM servis hesabı Render'a Secret File
olarak yüklenmeden canlıda "kuru mod"da kalır (#70).

## #70 — Dağıtım 🟠

**Bitti:** `docker-compose.yaml` (message + message_db + dbmate satırı),
`gateway/nginx.conf` (`/message-api/` + WebSocket `Upgrade` map'i, nginx syntax testi
geçti), `render.yaml` (`lezzet-message`), `web/vercel.json` (REST rewrite; `/ws` hariç
tutuldu çünkü Vercel WebSocket taşımaz), `deploy/k8s/` (Service + Deployment 2 replica,
HPA 2–6, migrate job, ConfigMap, Secret örneği).

**Kalan ölçüm:** `docker compose up -d --scale message=2` ile iki replica arasında
Pub/Sub teslimi ve k6 ile 200 eşzamanlı WebSocket bağlantısında p95 gecikme.

---

**Canlı (2026-09-25):** Render'da `message_db` açıldı (5. veritabanı), business'ın
`messaging_enabled` + message'ın 2 migration'ı `scripts/uzak_migration` ile uygulandı —
push'TAN ÖNCE (yeni business kodu sütunu okuyor). Blueprint `lezzet-message`'ı
(`srv-dar8go60tbcc739e66t0`) oluşturdu; sırlar girilince ayağa kalktı. Render adresinden
doğrudan uçtan uca geçti: arama · istek/kabul · DM · `wss://` üzerinden anlık `message.new`.
**Vercel (çözüldü):** bugünkü dağıtımlar "Build Failed" idi — `vercel.json` şema doğrulaması
`routes[7]` içindeki `_comment` alanını reddediyordu (ileri bakış değil). Alan kaldırıldı,
`/message-api/*` kapıda 401 (rota canlı). **FCM (çözüldü):** servis hesabı lezzet-business'a
Secret File (`fcm.json`) olarak yüklendi, yol `render.yaml`'da.
**Canlıda uçtan uca doğrulandı (Vercel APK + emülatör):** demo hesap mert ile giriş → jeton
kaydı · elif'in mesajı uygulama arka plandayken "elif_gezgin / Canlı push testi: akşam 8?"
bildirimi olarak geldi → dokununca sohbet açıldı · uygulamadan canlıya mesaj gönderildi.
**Render örnek sayısı: 1** (kullanıcı kararı, 2026-09-25). Render'ın yük dengeleyicisi birden çok
örneği aynı adresin arkasına koyuyor ama ücretsiz planda ölçekleme yok; ücretli tipe geçilmedi.
Çok kopya yerelde (compose) ve K8s manifestlerinde (2–6 HPA) kanıtlanıyor.

### Çok kopya ölçümü (yerel compose, 2026-09-25) — `scripts/load/mesaj_ws.py`

**Zemin:** Windows 11 + Docker Desktop (12 CPU, 8 GB), compose; tek Postgres, iki Redis,
nginx gateway (`/message-api/` rate-limit'siz; servis içi 300 mesaj/saat/kullanıcı).
Senaryo: N çift kullanıcı, 2N eşzamanlı WebSocket (gateway üzerinden), 5 tur; her turda
N gönderici AYNI ANDA birer mesaj POST eder; ölçülen = POST anından alıcının soketine
`message.new` düşmesine kadar (uçtan uca teslim).

**Doğruluk (2 kopya):** Ayşe kopya 1'e, Burak kopya 2'ye doğrudan bağlıyken çapraz teslim
55–92 ms, "yazıyor" 3 ms, çift teslim yok. Gateway 40 isteği 19/21 dağıttı; 200 soket 101/99.

| Koşul | Soket | Eşzamanlı gönderici | teslim p50 | p95 | p99 | Hata |
|---|---|---|---|---|---|---|
| 2 kopya, 10 çift | 20 | 10 | 120 ms | 193 ms | 224 ms | 0 |
| 1 kopya, 100 çift, **4 istemci süreci** | 200 | 100 | ~490 ms | ~690 ms | — | 0 |
| **2 kopya**, 100 çift, 4 istemci süreci | 200 | 100 | **~275 ms** | **~490 ms** | ~560 ms | 0 |

Her koşulda: 0 bağlantı hatası, 0 POST hatası, 0 kayıp mesaj.

**Hipotez** ("200 soket, p95 < 200 ms"): düşük eşzamanlılıkta TUTTU (p95 193 ms); 100 mesajlık
eşzamanlı patlamada **ÇÜRÜDÜ** (p95 ~490 ms, 2 kopya). İkinci kopya p50'yi ~%45, p95'i ~%30 düşürdü.

**Ölçüm hatası dersi:** ilk ölçüm tek Python sürecinden yapıldı ve p95 **2,6 sn** çıktı; 1 ile 2 kopya
aynı sonucu verdi. Ayırma adımları: sunucu içi POST süresi (log `duration_ms`) p50 12 / p95 266 ms
→ gecikme uygulamanın DIŞINDA; gateway atlanınca değişmedi (nginx değil); `synchronous_commit=off`
değiştirmedi (fsync değil, ayar geri alındı); yük 4 sürece bölününce p95 2,6 sn → 0,69 sn. Yani
ilk sayının ~%75'i **yük üreticisinin kendisiydi**. Rapordaki sayılar dağıtık üreticiyle.

Tekrar: `docker compose up -d --no-deps --scale message=2 message`, sonra ağ içinden
`python -m scripts.load.mesaj_ws --cift 25 --tur 5 --ofset {0,50,100,150}` (4 paralel süreç).

## Ortak notlar

- **Kullanıcı adı arama ucu** (`/user-api/users/search`) Faz 8'de açıldı: önek araması
  `username_lower` indeksini kullanır, LIKE joker karakterleri kaçışlanır, arayan
  kendini sonuçta görmez, `role=business` çağıramaz.
- **Yeni testler:** `tests/test_message_iskelet.py` (12), `test_message_arkadaslik.py` (20),
  `test_message_sohbet.py` (21), `test_message_gercek_zamanli.py` (7),
  `test_message_sosyal.py` (6), `test_user_arama.py` (6) — **72 yeşil** (2026-09-25).
- **Yeni env anahtarları** (`.env.example`'a yazıldı): `MESSAGE_DB_URL`,
  `MESSAGE_SERVICE_URL`, `MESSAGE_BUSINESS_SETTING_TTL`, `MESSAGE_WS_PING_INTERVAL`.
