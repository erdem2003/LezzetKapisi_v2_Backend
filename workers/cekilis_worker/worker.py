"""
Çekiliş Worker (#51) — cekilis.md §6.3'teki zamanlayıcıyı çalıştırır.

`shared/consumer.py` KULLANILMAZ: bu worker bir Redis Stream tüketicisi DEĞİL, bir
Redis ZSET'i (`cekilis:zamanlayici`, skor = katilim_bitis epoch) periyodik olarak
yokluyor. Çekiliş açılırken (`routers/cekilis.py::create_cekilis`) ZADD edilir; bu
worker süresi geçmiş kayıtları ZRANGEBYSCORE ile bulup işletme servisinin
`/internal/cekilisler/{id}/cek` ucunu POST eder, sonra ZREM eder.

`rule.md` KURAL 4 ("cronjob yok, iş mantığı event/worker ile") İLE GÖRÜNÜRDEKİ ÇELİŞKİ:
kuralın hedefi v1'deki hatayı tekrarlamamaktı — iş mantığını birkaç dakikada bir TÜM
TABLOYU tarayarak yeniden hesaplamak. Burada tetikleyen olay ZAMANIN KENDİSİ ve başka
hiçbir sinyal yok (kullanıcı bir şey yapmıyor ki event çıksın); taranan şey de tüm
tablo değil, süresi geçmiş birkaç ZSET üyesi. `shared/consumer.py`'nin XAUTOCLAIM idle
kontrolü de zaten zaman temelli bir yoklama — desen projeye yabancı değil.

DİĞER WORKER'LARDAN (rating/push/mail) FARKI — neden asyncio + httpx:
kardeşleri sync `redis` + `requests` kullanıyor çünkü StreamConsumer'ın bloklayan
XREADGROUP döngüsüyle birebir uyumlular. Bu worker'ın kendi döngüsü yok, HTTP çağrısı
+ uyku var; test paketi (`tests/`) ağa hiç çıkmıyor (ASGITransport) — `tick()`'in bir
`httpx.AsyncClient` alması, üretimde gerçek ağa, testte doğrudan business FastAPI
uygulamasına (ASGITransport) bağlanmasını sağlıyor. Bu, projenin geri kalanındaki
test felsefesiyle (gerçek HTTP yok) tutarlı kalmanın tek yolu.

Worker DB'ye DOKUNMAZ — yalnızca sahibinin internal ucuna POST atar (rating_worker
deseninin aynısı).

Çalıştırma (proje kökünden):
    python -m workers.cekilis_worker.worker
"""

import asyncio
import logging
import time

import httpx
import redis.asyncio as redis

from shared.event_bus import CEKILIS_ZAMANLAYICI_KEY, KARAR_ZAMANLAYICI_KEY, REZ_ZAMANLAYICI_KEY
from shared.internal_token import internal_headers
from shared.logging_setup import setup_logging
from workers.cekilis_worker.config import settings

setup_logging("cekilis-worker")
log = logging.getLogger("cekilis-worker")

HTTP_TIMEOUT = 10  # saniye
BATCH = 50          # bir turda en fazla bu kadar süresi geçmiş çekiliş işlenir
# 5xx sonrası deneme sınırı. Çekim artık tek transaction: 5xx'te hiçbir şey yazılmıyor,
# yani tekrar denemek güvenli — ama "tohum bulunamadı" gibi KALICI bir hatada worker
# her poll turunda sonsuza dek aynı ucu çağırıyordu (denetim 2026-09-25).
MAX_DENEME = 5
DENEME_KEY = "cekilis:deneme"   # hash: cekilis_id -> başarısız 5xx sayısı
REZ_DENEME_KEY = "rezervasyon:deneme"   # hash: üye -> başarısız 5xx sayısı
KARAR_DENEME_KEY = "karar:deneme"        # hash: karar_id -> başarısız 5xx sayısı


async def tick(r: "redis.Redis", client: httpx.AsyncClient) -> None:
    """Döngünün tek turu. Testler bunu doğrudan çağırabilsin diye ayrı (StreamConsumer
    ile aynı prensip: tick, `run`'dan bağımsız test edilebilir olmalı)."""
    now = time.time()
    due = await r.zrangebyscore(CEKILIS_ZAMANLAYICI_KEY, min=0, max=now, start=0, num=BATCH)
    for cekilis_id in due:
        url = f"{settings.business_service_url}/business-api/internal/cekilisler/{cekilis_id}/cek"
        try:
            resp = await client.post(url, headers=internal_headers(), timeout=HTTP_TIMEOUT)
        except Exception as e:
            # Ağ hatası — GEÇİCİ, kayıt ZSET'te kalır, sonraki turda tekrar denenir.
            log.warning("cekilis cekme sirasinda ag hatasi, tekrar denenecek: %s: %s", cekilis_id, e)
            continue

        # 200 (çekildi/iptal), 404 (çekiliş bulunamadı), 409 (yarış durumu, zaten
        # çekilmiş) — hepsi "artık zamanlanmasın" demek. Yalnızca 5xx (business
        # servisi ayakta değil/hata verdi) kaydı ZSET'te bırakır (retry).
        if resp.status_code < 500:
            await r.zrem(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)
            await r.hdel(DENEME_KEY, cekilis_id)
            log.info("cekilis cekildi: id=%s durum=%s", cekilis_id, resp.status_code)
        else:
            deneme = await r.hincrby(DENEME_KEY, cekilis_id, 1)
            if deneme >= MAX_DENEME:
                # Kalıcı hata: zamanlamadan düşür, görünür şekilde logla (elle müdahale).
                await r.zrem(CEKILIS_ZAMANLAYICI_KEY, cekilis_id)
                await r.hdel(DENEME_KEY, cekilis_id)
                log.error("cekilis %d denemede cekilemedi, zamanlamadan cikarildi: %s (HTTP %s)",
                          deneme, cekilis_id, resp.status_code)
            else:
                log.warning("cekilis cekme basarisiz (5xx, %d/%d), tekrar denenecek: %s",
                            deneme, MAX_DENEME, cekilis_id)


async def _zset_tick(r: "redis.Redis", client: httpx.AsyncClient, anahtar: str, deneme_key: str,
                    url: str, parametre: str, etiket: str) -> None:
    """Zamanı gelen ZSET üyeleri için iç ucu çağırır. Çekilişle aynı kural: < 500 → ZSET'ten
    düşür (uygulanamayan üye de no-op sayılır), 5xx → MAX_DENEME'ye kadar tekrar."""
    due = await r.zrangebyscore(anahtar, min=0, max=time.time(), start=0, num=BATCH)
    for uye in due:
        try:
            resp = await client.post(url, params={parametre: uye}, headers=internal_headers(), timeout=HTTP_TIMEOUT)
        except Exception as e:
            log.warning("%s zamanlayici ag hatasi, tekrar denenecek: %s: %s", etiket, uye, e)
            continue
        if resp.status_code < 500:
            await r.zrem(anahtar, uye)
            await r.hdel(deneme_key, uye)
        else:
            deneme = await r.hincrby(deneme_key, uye, 1)
            if deneme >= MAX_DENEME:
                await r.zrem(anahtar, uye)
                await r.hdel(deneme_key, uye)
                log.error("%s zamanlayici %d denemede islenemedi: %s (HTTP %s)",
                          etiket, deneme, uye, resp.status_code)


async def rez_tick(r: "redis.Redis", client: httpx.AsyncClient) -> None:
    """Faz 11 — rezervasyon zamanlayıcısı (hatırlatma + süresi dolan istek)."""
    await _zset_tick(r, client, REZ_ZAMANLAYICI_KEY, REZ_DENEME_KEY,
                     f"{settings.business_service_url}/business-api/internal/rezervasyon/zamanlayici",
                     "uye", "rezervasyon")


async def karar_tick(r: "redis.Redis", client: httpx.AsyncClient) -> None:
    """Faz 12 — süresi dolan grup kararları. Karar message servisinde: iç uç oradadır."""
    await _zset_tick(r, client, KARAR_ZAMANLAYICI_KEY, KARAR_DENEME_KEY,
                     f"{settings.message_service_url}/message-api/internal/karar/zamanlayici",
                     "karar_id", "karar")


async def main() -> None:
    r = redis.from_url(
        settings.redis_queue_url, decode_responses=True,
        socket_connect_timeout=1, socket_timeout=2,
    )
    log.info("Worker basladi. poll_interval_s=%d", settings.poll_interval_s)
    async with httpx.AsyncClient() as client:
        while True:
            try:
                await tick(r, client)
            except Exception:
                log.exception("tick basarisiz")
            try:
                await rez_tick(r, client)
            except Exception:
                log.exception("rezervasyon tick basarisiz")
            try:
                await karar_tick(r, client)
            except Exception:
                log.exception("karar tick basarisiz")
            await asyncio.sleep(settings.poll_interval_s)


if __name__ == "__main__":
    asyncio.run(main())
