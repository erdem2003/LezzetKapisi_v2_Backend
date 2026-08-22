---
name: backend-dilim
description: Lezzet Kapısı v2 backend'ine yeni bir özellik dilimi ekleme sırası ve kontrol listesi — migration (dbmate) → repository (asyncpg ham SQL) → schema (pydantic) → router (FastAPI) → test (pytest) → event/cache/gateway kontrolü. Yeni tablo, yeni sütun, yeni endpoint, yeni worker, yeni stream ya da yeni servis eklenirken MUTLAKA bu skill'i kullan. "favori tablosu ekle", "istatistik ucu yaz", "yoruma cevap ekle", "şu alanı businesses'a ekle", "yeni worker", "internal uç" gibi her istekte devreye girer. Mikroservis sınırı (cross-DB join yasağı), internal token, cache invalidasyonu ve idempotentlik burada denetlenir.
---

# Backend Dilimi İnşası

Bu depoda bir özellik "bir dosya yazmak" değil, **altı adımlı bir dilim**. Sıra tesadüfi
değil: her adım bir sonrakinin ne yazacağını belirler, ve bu sıra izlendiğinde geriye dönüp
düzeltme neredeyse hiç olmuyor.

Amaç sadece çalışan kod değil — **yanındaki dosyadan ayırt edilemeyen** kod.

---

## 0. Önce karar: bu iş nereye ait?

Kod yazmadan önce üç soruyu cevapla ve cevabı kullanıcıya bir cümleyle söyle. Yanlış
cevap, sonradan taşınması pahalı bir hatadır.

**(a) Hangi veritabanı?** Veri, **birlikte okunduğu yerde** durur.
- Yorumla birlikte okunan şey (oy sayısı, bildirim durumu, cevap) → `business_db` / `menu_db`
- Kullanıcıyla birlikte okunan şey (favori, tercih, rozet) → `user_db`
- Kimlik/oturum → `auth_db`

Bu ayrımı savunabilmelisin: aksi hâlde her liste sorgusu cross-DB birleştirme ister.

**(b) Senkron mu asenkron mı?** Kullanıcının cevabı bekleyeceği iş senkron; ağır/tekrarlı
hesap (ortalama, sınıflandırma, mail, toplu silme) **event + worker**. Cronjob/polling yok.

**(c) Başka servisin verisine ihtiyaç var mı?** Varsa **JOIN atma**. İki seçenek:
1. Mobil iki ucu ayrı çağırıp birleştirir — **tercih bu** (bağımlılık yaratmaz).
2. Servis, diğerinin `internal/` ucunu HTTP ile çağırır — `curated`'da yapıldı ve
   bir bağımlılık yarattı (Business düşerse Menu'nün `curated`'ı da düşer). Bilerek seç.

---

## 1. Migration

`services/<servis>/migrations/YYYYMMDDHHMMSS_snake_case_ad.sql` — **dbmate** formatı.

```sql
-- Neden bu tasarım: (kısa gerekçe — bu depoda her migration'ın başında var)

-- migrate:up
CREATE TABLE ...;
CREATE INDEX ...;

-- migrate:down
DROP TABLE IF EXISTS ...;
```

- **`-- migrate:down` zorunlu.** 16 migration'ın 16'sında var; eksik bırakma.
- Zaman damgası dosya sırasını belirler — mevcut en büyükten sonrasını seç.
- `ON DELETE CASCADE` ilişkili tabloda; sayaç tabloları (`*_stats`) hedefin PK'sını paylaşır.
- Seed verisi ayrı migration (`..._seed_*.sql`) ve `tests/conftest.py`'de TRUNCATE
  listesine **girmez**.
- İndeks: hangi sorgu için eklediğini yorumda yaz. Kısmi indeks bu depoda kullanılıyor
  (`WHERE classified = false`) — filtrelenen bir tarama varsa düşün.

Uygulama: `dbmate` PATH'te yoksa test yolu migration'ları zaten uyguluyor
(`tests/_migrations.py`), ama gerçek DB'ye elle uygulamayı unutma.

---

## 2. Repository — ham SQL

`services/<servis>/repository/<konu>_repo.py`. ORM yok, sorgular elle yazılır.

```python
import asyncpg

DB = asyncpg.Pool | asyncpg.Connection      # pool da connection da kabul edilir
_COLS = """business_id, business_name, ..."""

async def get_x(db: DB, x_id: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(f"SELECT {_COLS} FROM ... WHERE ... = $1", x_id)
```

Kurallar:
- Parametreler **daima** `$1, $2` — string birleştirme ile değer gömme yok.
- Kolon listeleri modül seviyesinde `_COLS` sabitinde; f-string ile **yalnız kolon adları** gömülür.
- **Dinamik sıralama/filtre whitelist sözlüğünden çözülür** (`_SEARCH_SORT` deseni).
  Kullanıcıdan gelen adı asla doğrudan SQL'e koyma.
- Birden çok yazma varsa transaction:
  ```python
  async with pool.acquire() as conn:
      async with conn.transaction():
          ...
  ```
- **İdempotentlik iki desenden biriyle sağlanır:**
  - *Sıfırdan yeniden hesap:* `recompute_stats` gibi — event değer taşımaz, worker `avg()` alır.
  - *Koşullu güncelleme:* `UPDATE ... WHERE id=$1 AND classified=false RETURNING ...` —
    satır dönmezse no-op.
- PostGIS: `ST_MakePoint(lng, lat)::geography` — **önce boylam**. Yakınlık
  `ST_DWithin`, mesafe `ST_Distance`.
- Dönüş tipleri: `asyncpg.Record | None`, `list[asyncpg.Record]`, `None`, `bool`, `float | None`.
  Router `dict(row)`'a çevirir.

---

## 3. Schema — pydantic v2

`services/<servis>/schemas.py` (tek dosya, klasör değil).

- `XCreate` / `XUpdate` (tüm alanlar `| None = Field(default=None)`) / `XOut` / `XRequest`.
- Doğrulama şemada: `Field(min_length=, max_length=, ge=, le=)`. Yıldız 0–5,
  fiyat/performans 0–10, yorum 1–2000 karakter.
- **Kimlik istekten alınmaz.** `business_id` / `user_id` / `email` gövdede gelmez; `sub`'tan okunur.
- Miras alt tipler için kullanılır (`BusinessNearbyOut(BusinessOut)` + `mesafe_m`).

---

## 4. Router

`services/<servis>/routers/<konu>.py` — `APIRouter(prefix="/<servis>-api", tags=[...])`.

```python
@router.post("/x", status_code=201, response_model=XOut)
async def create_x(body: XCreate, user: CurrentUser = Depends(require_role("business"))):
    pool = get_pool()                      # await YOK
    row = await repo.create_x(pool, UUID(user.user_id), **body.model_dump())
    if row is None:
        raise HTTPException(status_code=409, detail="... zaten var.")
    return dict(row)
```

Kontrol listesi:

- [ ] **Rota sırası:** sabit yollar (`/me`, `/search`, `/curated`, `/batch`) `/{id}`'den **önce**.
- [ ] **Yetki üç katman:** kimlik `Depends(get_current_user)` (401) · rol
      `Depends(require_role("user"|"business"))` (403) · sahiplik `str(id) != user.user_id → 403`.
      Sahiplik kontrolü uçta elle yapılır, dependency'de değil.
- [ ] **Internal uç ise** `dependencies=[Depends(require_internal_token)]` ve yol
      `/<servis>-api/internal/...` (gateway regex'i bunu 404'ler).
- [ ] **Hata mesajları Türkçe ve kullanıcıya dönük:** *"Yalnızca kendi işletmeni düzenleyebilirsin."*
- [ ] **Event yayını best-effort:**
      ```python
      try:
          await event_bus.publish(event_bus.STREAM_X, {"source": ..., "target_id": ...})
      except Exception as e:
          logger.warning("... kuyruga birakilamadi (islem yine de tamam): %s", e)
      ```
      **Tek istisna:** kullanıcının işlemi event olmadan anlamsızlaşıyorsa (doğrulama kodu,
      hesap silme) publish patlarsa **503** dön. Hangisi olduğunu bilerek seç ve yorumda yaz.
- [ ] **Cache:** sabit veriyi cache'le (`_x_key()` üreticisi modül seviyesinde, TTL sabiti
      yanında), oynak sayacı **cache'leme**. Yazma sonrası `cache.delete(...)`.
      Cache'lenmiş listeye taze sayaç bindirme deseni: `_attach_stats(pool, cached)`.

---

## 5. Test

Kökteki `tests/` klasörüne `test_<konu>.py`. Çalıştırma: proje kökünden `python -m pytest`.

```python
async def test_baskasinin_isletmesini_duzenleyemez(business_client, auth_header):
    """Sahiplik kuralı: sub != business_id ise 403 — aksi hâlde herkes herkesi düzenler."""
    resp = await business_client.patch(f"/business-api/businesses/{BASKA_ID}",
                                       json={"description": "x"},
                                       headers=auth_header(BENIM_ID, role="business"))
    assert resp.status_code == 403
```

- `asyncio_mode=auto` — marker yazma.
- Fixture'lar: `auth_client` · `user_client` · `business_client` · `chatbot_client` ·
  `auth_header(user_id, role)` · `internal_headers` · `sent_mails` · `kuyruk_bozuk`.
- Yeni servis eklediysen `conftest.py`'deki `SERVICES` sözlüğüne (db adı + TRUNCATE
  edilecek tablolar) ve yeni bir client fixture'a ihtiyacın var.
- Ağa çıkılmaz: `httpx.ASGITransport`. Redis/SMTP `autouse` fixture ile sahte.
- **Bu depoda test edilmeye değer görülen dört şey:** yetki (401/403), internal token,
  idempotentlik (aynı event iki kez), ve akışın kendisi (kayıt→doğrula→giriş).
  Yeni dilimin bunlardan hangilerine dokunduğunu düşün ve o testi yaz.
- Test adları Türkçe ve "neyi neden sınıyoruz" docstring'i ile.

---

## 6. Bitirme kontrolü

- [ ] `python -m pytest` **yeşil** (sayıyı söyle: "97 test yeşil").
- [ ] Yeni servis/stream eklendiyse: `gateway/nginx.conf` · `.env` **ve `.env.example`** ·
      `docker-compose.yaml` · `Dockerfile` · `tests/conftest.py`.
- [ ] Yeni internal uç dışarıdan 404 dönüyor (gateway), tokensiz 403 (servis).
- [ ] Cache'lenen bir alan değiştiyse invalidasyon satırı var.
- [ ] Log/print satırlarında **Türkçe karakter yok** (Windows cp1254).
- [ ] Sır eklenmedi; yeni env anahtarı `.env.example`'a yazıldı.
- [ ] Mimari veya kapsam değiştiyse `../LezzetKapisiv2Hafiza/RAKIP_ANALIZI.md` güncellendi
      (rule.md KURAL 5).

---

## Yeni worker eklemek

`shared/consumer.py` sayesinde bu neredeyse ücretsiz — worker'ın kendi retry/DLQ/XAUTOCLAIM
kodu **yazılmaz**:

```python
GROUP = "cg-<ad>"
CONSUMER = f"<ad>-worker-{socket.gethostname()}"
STREAMS = (STREAM_X,)

def handle(fields: dict) -> None:
    try:
        service_client.do(fields.get("source"), fields.get("target_id"))
    except UnknownSource as e:
        log.warning("Atlaniyor (kalici): %s", e)   # kalıcı hata → ACK'lenir
        return

def main() -> None:
    StreamConsumer(redis_url=settings.redis_queue_url, streams=STREAMS,
                   group=GROUP, consumer=CONSUMER, handler=handle, log=log).run()
```

**Handler sözleşmesi** (bunu yanlış anlamak en sık hata):
- başarı → sessizce dön → **ACK**
- **kalıcı** sorun (tanımsız kaynak, silinmiş kayıt) → logla, sessizce dön → **ACK**
  (retry etmenin faydası yok, sonsuza kadar dener)
- **geçici** sorun (servis ayakta değil, timeout) → **exception fırlat** → retry, 5. denemede DLQ

Worker **DB'ye dokunmaz** — sahibinin `internal/` ucunu `requests` + `internal_headers()`
ile çağırır. Worker `shared/internal_token` kullanır (FastAPI çekmez),
`shared/internal_auth` değil.

Yeni stream eklerken: `shared/event_bus.py`'ye sabit + `docker-compose.yaml`'a worker
servisi + `python -m scripts.dlq` ile izlenebildiğini doğrula.

---

## Bu depoda tekrar tekrar yapılan hatalar

| Hata | Sonuç |
|------|-------|
| `/{id}` rotasını `/me`'den önce tanımlamak | `me` bir UUID sanılır, 422 |
| `ST_MakePoint(lat, lng)` | Yakınlık sorgusu sessizce yanlış sonuç verir |
| Sayaç tablosunu cache'lemek | Oy verildiği hâlde ekranda eski ortalama |
| Event'e değeri koymak | İdempotentlik kaybolur; iki kez işlenirse toplam bozulur |
| `.env`'e ekleyip `.env.example`'a eklememek | Başka makinede servis açılmaz (şu an 3 anahtar böyle) |
| Worker'a FastAPI bağımlılığı sızdırmak | İmaj şişer; F1'de bu yüzden `internal_token` ayrıldı |
| Log'da Türkçe karakter | `UnicodeEncodeError`, worker düşer |
