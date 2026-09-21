"""
Kuyruk derinligi exporter'i (#41) — Prometheus'un okuyabilecegi bicimde Redis
Streams'in kuyruk durumunu disari verir.

NEDEN AYRI KUCUK BIR SERVIS: Prometheus yalnizca HTTP /metrics cekebilir, Redis
komutu calistiramaz. Resmi `redis_exporter` genel Redis metrikleri (bellek,
komut sayisi...) verir ama STREAM/GRUP bazinda ozel bir sorgu calistirmaz — bu
yuzden bu kucuk script yazildi.

⚠️ BURADA DUZELTILEN GERCEK BIR HATA (canli test sirasinda yakalandi, tahmini
DEGIL): ILK TASARIM tek metrik olarak yalnizca XLEN veriyordu ("kuyruk derinligi
(XLEN stream:*)" — gorev tanimindaki ilk oneri buydu). Canli denemede STAR
stream'i zaten ~1000 kayit tasiyordu VE tuketici grubunun `lag`i 0'di (hepsi
islenmisti) — yani XLEN, ACK'lenmis is SILINMEDIGI icin (Redis Streams entry'leri
XDEL/XTRIM olmadan kendiliginden kaybolmaz, yalnizca MAXLEN ~10000'i asinca
BUDANIR) hicbir zaman GERCEKTEN dusmuyor; yeni is islense de islenmese de sadece
YUKARI gidiyor ya da duz kaliyor. Bu, docs/olcumler.md #40(c)'de zaten yazili olan
UYARININ AYNISI: "yalniz XPENDING'e bakmak yanlis... dogrusu lag+pending". Ayni
mantik burada da gecerli: panoda TEPE + DUSUS gormek (faz4.md #41 bitme olcutu)
icin dogru sinyal ham XLEN DEGIL, tuketici grubunun GERCEKTEN BEKLEYEN isi
(lag + pending) — bu yuzden asil metrik `lk_queue_backlog` olarak yeniden
tasarlandi. Ham XLEN yine de `lk_queue_depth` olarak SAKLANDI (toplam stream
boyutu farkli bir soruya cevap verir: "MAXLEN budamasina ne kadar yaklastik?").

TEK GERCEK KAYNAK: stream adlari BURADA elle listelenmiyor, shared/event_bus.py
modulundeki STREAM_* sabitlerinden OTOMATIK cikariliyor. Tuketici GRUP adlari ise
(cg-rating, cg-mail, ...) her worker'in kendi worker.py'sinde tanimli sabitler —
oradan import etmek worker'in tum config/bagimlilik agacini (env degiskenleri,
internal token vb.) surukler, exporter'i gereksiz kirilgan yapardi. Bu yuzden
asagidaki STREAM_GROUP haritasi ELLE tutuluyor; her worker.py'deki `GROUP = ...`
satiriyla SENKRON kalmali (yeni worker eklenirse buraya bir satir eklenir).

METRIKLER:
  lk_queue_backlog{stream=...} = lag + pending (tuketici grubunun GERCEKTEN
      islemedigi is sayisi) — panodaki TEPE+DUSUS bunu kullanir.
  lk_queue_depth{stream=...}   = XLEN (stream'in TOPLAM boyutu, MAXLEN budamasi
      ile sinirli) — ikincil/teshis amacli.
  lk_queue_exporter_up          = 1 son Redis sorgusu basariliysa.

Calistirma:
    python monitoring/queue_exporter/main.py
    (REDIS_QUEUE_URL, QUEUE_EXPORTER_PORT, QUEUE_EXPORTER_POLL_S env'den okunur)
"""

import logging
import os
import time

import redis
from prometheus_client import Gauge, start_http_server

from shared import event_bus

# --- Izlenecek stream'ler: shared/event_bus.py'deki STREAM_* sabitlerinden ---
# CEKILIS_ZAMANLAYICI_KEY gibi "STREAM_" ile baslamayan sabitler otomatik disarida
# kalir (o bir ZSET anahtari, stream degil — bkz. event_bus.py yorumu).
STREAMS = sorted(
    v for k, v in vars(event_bus).items()
    if k.startswith("STREAM_") and isinstance(v, str) and v.startswith("stream:")
)

# --- Stream -> tuketici grubu haritasi (her worker.py'deki GROUP ile ESLESMELI) ---
STREAM_GROUPS = {
    event_bus.STREAM_MAIL: "cg-mail",               # workers/mail_worker/worker.py
    event_bus.STREAM_STAR: "cg-rating",              # workers/rating_worker/worker.py
    event_bus.STREAM_PRICE: "cg-rating",             # rating-worker AYNI grup: star+price birlikte
    event_bus.STREAM_COMMENT: "cg-nlp",              # workers/nlp_worker/worker.py
    event_bus.STREAM_PUSH: "cg-push",                # workers/push_worker/worker.py
    event_bus.STREAM_ACCOUNT_DELETED: "cg-account",  # workers/account_worker/worker.py
}

POLL_INTERVAL_S = float(os.getenv("QUEUE_EXPORTER_POLL_S", "2"))
EXPORTER_PORT = int(os.getenv("QUEUE_EXPORTER_PORT", "9200"))
REDIS_QUEUE_URL = os.getenv("REDIS_QUEUE_URL", "redis://localhost:6380/0")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("queue-exporter")

# Gauge (Counter degil): deger hem artar hem azalir.
queue_backlog = Gauge(
    "lk_queue_backlog",
    "Tuketici grubunun GERCEKTEN bekleyen isi (lag + pending) — panonun asil metrigi",
    ["stream"],
)
queue_depth = Gauge(
    "lk_queue_depth",
    "Redis Stream XLEN — TOPLAM kayit sayisi (MAXLEN budamasiyla sinirli, ikincil metrik)",
    ["stream"],
)
scrape_ok = Gauge("lk_queue_exporter_up", "1 = son Redis sorgusu basarili, 0 = basarisiz")


def bekleyen(r: redis.Redis, stream: str, grup: str) -> int:
    """cg'nin lag + pending toplami — scripts/load/kuyruk.py'deki bekleyen()'in aynisi.

    YALNIZCA pending'e bakmak YANLIS: pending "okundu ama ACK'lenmedi" demektir;
    XADD'den hemen sonra worker henuz okumadigi icin 0 doner. `lag` ise "gruba
    hic teslim edilmemis" sayisidir; TOPLAMI gercek is yukunu verir.
    """
    try:
        for g in r.xinfo_groups(stream):
            if g["name"] == grup:
                lag = g.get("lag")
                return int(g.get("pending", 0)) + int(lag if lag is not None else 0)
    except Exception:
        pass
    return 0


def dongu() -> None:
    # socket_timeout KISA: Redis dusunce exporter asilip kalmasin (#40'taki cache
    # timeout'suzluk hatasinin ayni sinifindan bir hata burada BASTAN onlendi).
    r = redis.from_url(
        REDIS_QUEUE_URL, decode_responses=True,
        socket_timeout=2, socket_connect_timeout=2,
    )
    while True:
        try:
            for s in STREAMS:
                queue_depth.labels(stream=s).set(r.xlen(s))
                grup = STREAM_GROUPS.get(s)
                queue_backlog.labels(stream=s).set(bekleyen(r, s, grup) if grup else 0)
            scrape_ok.set(1)
        except Exception as exc:   # Redis gecici erisilemez olabilir — dongu OLMEZ
            log.warning("redis sorgusu basarisiz: %s", exc)
            scrape_ok.set(0)
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    log.info("kuyruk exporter :%s -> %s stream izleniyor: %s", EXPORTER_PORT, len(STREAMS), STREAMS)
    start_http_server(EXPORTER_PORT)
    dongu()
