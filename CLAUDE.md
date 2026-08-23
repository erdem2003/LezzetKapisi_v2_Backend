# CLAUDE.md — LezzetKapisiv2Backend

Bu dosya, **Lezzet Kapısı v2 backend** projesinde çalışırken Claude Code'a rehberlik eder.
Türkçe konuşulan bir projedir; yanıtlar ve dokümantasyon **Türkçe** olmalıdır.

---

## Proje Kimliği

Lezzet Kapısı, kullanıcıların işletmeleri ve yemekleri **yıldız (0–5)**, **yorum** ve **fiyat/performans (0–10)**
ile değerlendirdiği bir platformdur. Bu repo, platformun **mikroservis backend**'idir.

## Mimari Özet (kısa)

- **Tam mikroservis**, database-per-service.
- **PostgreSQL** — `asyncpg` ile **ham SQL** (ORM/SQLAlchemy YOK). Migration: `.sql` + `dbmate`/`yoyo`.
- **Redis** — cache ve kuyruk **ayrı rol** (cache=`allkeys-lru`, queue=`noeviction`). Kuyruk = **Redis Streams + Consumer Group**, **iş türü başına ayrı stream** (`stream:star`/`stream:comment`/`stream:mail`).
- **JWT** kimlik + **SMTP (`smtplib`) e-posta doğrulama** (kod → Redis TTL) & hoş geldin maili (Mail Worker).
- **Media Service → Google Cloud Storage.**
- **Cronjob yok**; hesaplamalar **event/worker** ile — **Rating Worker · NLP Worker · Mail Worker** (her biri yalnızca kendi stream'ini okur).
- AI: BERT yorum sınıflandırma · YOLO yemek tanıma · LangGraph+RAG chatbot.
- Dağıtım: **Google Kubernetes Engine (GKE)**.

## Zorunlu Kurallar

- **Mikroservis uyumu:** bir servis başka servisin DB'sine dokunamaz; iletişim HTTP veya Redis event ile.
- **Hardcoded IP YASAK** — K8s Service DNS + env/ConfigMap. (v1 hatası tekrarlanmaz.)
- **Sırlar repoya konmaz** — K8s Secret / env; `.venv`, `.env`, credential `.gitignore`'da.
- İş mantığı (ortalama, etiket) **event-driven worker** ile; polling/cronjob değil.
- Detaylı kurallar: `hafiza/rule.md`.

## Özellik İş Akışı (otomatik)

Yeni bir **özellik / servis / endpoint / ekran** istendiğinde `uctan-uca-ozellik` skill'i
çalışır — kullanıcının ajan ya da skill adı söylemesi **gerekmez**.

`KEŞİF → PLAN → FAZLAR → UYGULA → TEST → DENETİM → DOKÜMAN`

**UI içeren iş** (yeni ekran / görünüm değişikliği) bu akışın içinden `figma-ui-workflow`'a
dallanır: 3 gerçek Figma alternatifi → **kullanıcı seçer** → seçilen çerçeve tek doğruluk
kaynağı → Compose. Backend-only işlerde Figma'ya gidilmez.

Faz sayısı işin büyüklüğüne göre: küçük iş 2 adım, büyük iş 5-9 faz. Bir faz doğrulanmadan
sonrakine geçilmez. Onay yalnız üç durumda beklenir: yeni ekran tasarımı (3 seçenek kuralı),
mimari değişiklik, geri alınamaz işlem.

**Ajan sorumlulukları:** `ozellik-planlayici` (keşif+plan, kod yazmaz) · `backend-mikroservis`
(backend) · `mobil-compose` (Android, diğer depo) · `test-ajani` (test+teşhis) ·
`kod-denetci` (denetim, kod değiştirmez) · `veri-sql` · `yapay-zeka` · `dagitim-devops` ·
`urun-rakip` (ne yapılmalı — *nasıl* değil).

**Bağlam ekonomisi:** tüm projeyi tarama · önce `grep` sonra `Read` · büyük dosyada yalnız
ilgili aralık · büyük araştırmayı subagent'a yaptır · ana konuşmaya kod değil sonuç dön.

## Referans Dokümanlar (Hafıza)

- Mimari şema: `hafiza/mimari.md`
- Veri modeli (PostgreSQL): `hafiza/veri_modeli.md`
- Eski proje analizi: `hafiza/legacy_analiz.md`
- **Merkez pano:** `hafiza/RAKIP_ANALIZI.md` — durum panosu, faz haritası, rakip matrisi, kapsam dışı kararlar
- **Durum ve mimari kararlar:** `hafiza/DURUM.md` — şu an neredeyiz, tamamlananlar, verilmiş kararlar
- **Madde ayrıntıları:** `hafiza/faz0.md` – `faz4.md` — ne, neden, nasıl, bitti sayılma ölçütü
- **#51 İşletme Çekilişi tasarımı:** `hafiza/cekilis.md` — tasarlandı, **kodlanmadı**;
  business-service genişletmesi (yeni servis DEĞİL), commit-reveal ile kanıtlanabilir çekiliş,
  QR ile kupon kullanımı, promosyon puanının ortalamadan dışlanması. **Para akmaz.**
  (`faz0` teslim edilebilirlik · `faz1` pazarlıksız çekirdek · `faz2` farklılaşma · `faz3` parite · `faz4` mühendislik vitrini)

## Önerilen Repo Yapısı

`gateway/` · `services/{auth,user,business,menu,media,notification,nlp,food-classification,chatbot}/` ·
`workers/{rating-worker,nlp-worker,mail-worker}/` · `libs/` · `deploy/{k8s,docker}/` · `docker-compose.yml`

Her serviste `repository/` **ham SQL** (asyncpg pool) tutar; `models/`/`alembic/` YOK, yerine `migrations/*.sql`.

---

## Ayrıntılı Referanslar (gerektiğinde OKU, otomatik yüklenmez)

| Dosya | Ne zaman aç |
|-------|-------------|
| `hafiza/backend.md` | Mimari karar sorgulanırken: neden PostgreSQL/Redis Streams/JWT, servis listesi, Redis topolojisi, cache stratejisi, PostGIS tasarımı |
| `hafiza/mobil.md` | Mobil tarafa dokunulurken: Retrofit/DataStore kurulumu, ekran listesi, DTO'lar, harita/konum akışı |

⚠️ Bu iki dosya bir zamanlar `@` ile **otomatik içe aktarılıyordu** ve her konuşmanın
başında ~14.8k token yüklüyordu — çoğu oturumda hiç kullanılmadan. Referans dosyası her
zaman gerekmez; gerektiğinde okunur. Yukarıdaki "Zorunlu Kurallar" bölümü, her oturumda
gerçekten bilinmesi gereken şeyleri zaten taşıyor.
