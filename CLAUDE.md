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
- Detaylı kurallar: `../LezzetKapisiv2Hafiza/rule.md`.

## Referans Dokümanlar (Hafıza)

- Mimari şema: `../LezzetKapisiv2Hafiza/mimari.md`
- Veri modeli (PostgreSQL): `../LezzetKapisiv2Hafiza/veri_modeli.md`
- Eski proje analizi: `../LezzetKapisiv2Hafiza/legacy_analiz.md`
- **Merkez pano:** `../LezzetKapisiv2Hafiza/RAKIP_ANALIZI.md` — durum panosu, faz haritası, rakip matrisi, kapsam dışı kararlar
- **Durum ve mimari kararlar:** `../LezzetKapisiv2Hafiza/DURUM.md` — şu an neredeyiz, tamamlananlar, verilmiş kararlar
- **Madde ayrıntıları:** `../LezzetKapisiv2Hafiza/faz0.md` – `faz4.md` — ne, neden, nasıl, bitti sayılma ölçütü
  (`faz0` teslim edilebilirlik · `faz1` pazarlıksız çekirdek · `faz2` farklılaşma · `faz3` parite · `faz4` mühendislik vitrini)

## Önerilen Repo Yapısı

`gateway/` · `services/{auth,user,business,menu,media,notification,nlp,food-classification,chatbot}/` ·
`workers/{rating-worker,nlp-worker,mail-worker}/` · `libs/` · `deploy/{k8s,docker}/` · `docker-compose.yml`

Her serviste `repository/` **ham SQL** (asyncpg pool) tutar; `models/`/`alembic/` YOK, yerine `migrations/*.sql`.

---

# Backend Referansı (hafızadan içe aktarıldı)

@../LezzetKapisiv2Hafiza/backend.md

# Mobil Referansı (hafızadan içe aktarıldı)

@../LezzetKapisiv2Hafiza/mobil.md
