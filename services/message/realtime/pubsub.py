"""
Redis Pub/Sub köprüsü — replica'lar arası anlık haber.

NEDEN STREAMS DEĞİL: `shared/event_bus.py` iş kuyruğudur (Streams + consumer group);
oradaki her mesaj EN AZ BİR KEZ işlenmek zorundadır. Buradaki duyuru ise kaybolabilir,
çünkü gerçek kayıt PostgreSQL'dedir: kullanıcı yeniden bağlandığında
`GET /conversations/{id}/messages?after=` ile farkı kayıpsız çeker. Kayıp olmayacak
şeyi kuyruğa, kaybolabilecek şeyi Pub/Sub'a koymak iki Redis rolünün ayrım sebebidir.

Kanal başına abone: `ws:user:{id}`. Tek global kanal yerine kullanıcı başına kanal
seçildi — aksi hâlde her replica, ilgilenmediği her mesajı okuyup atardı.
"""

import asyncio
import json
import logging

import redis.asyncio as redis

logger = logging.getLogger(__name__)

_client: "redis.Redis | None" = None
_pubsub = None
_dinleyici: asyncio.Task | None = None
# Duyuru geldiğinde çağrılacak işlev (ws router bağlar): (user_id, veri) -> None
_teslim = None


def kanal(kimlik: str) -> str:
    return f"ws:user:{kimlik}"


async def baslat(url: str, teslim) -> None:
    """Pub/Sub bağlantısını kurar ve dinleyici görevini başlatır.

    `teslim`: async (user_id: str, veri: dict) -> None — duyuruyu o kullanıcının
    bu süreçteki soketlerine yazan işlev (ConnectionManager.gonder).
    """
    global _client, _pubsub, _dinleyici, _teslim
    if _client is not None:
        return
    _teslim = teslim
    _client = redis.from_url(
        url,
        decode_responses=True,
        # cache.py'deki gerekçenin aynısı: timeout'suz istemci, Redis düşünce
        # bağlantıyı TCP zaman aşımına kadar asıyor.
        socket_connect_timeout=1,
        socket_timeout=None,      # ⚠️ dinleyici SÜREKLİ bekler; burada timeout OLMAZ
        retry_on_timeout=False,
    )
    _pubsub = _client.pubsub(ignore_subscribe_messages=True)
    _dinleyici = asyncio.create_task(_dinle(), name="ws-pubsub-dinleyici")


async def kapat() -> None:
    global _client, _pubsub, _dinleyici
    if _dinleyici is not None:
        _dinleyici.cancel()
        try:
            await _dinleyici
        except (asyncio.CancelledError, Exception):
            pass
        _dinleyici = None
    if _pubsub is not None:
        try:
            await _pubsub.aclose()
        except Exception:
            pass
        _pubsub = None
    if _client is not None:
        try:
            await _client.aclose()
        except Exception:
            pass
        _client = None


async def abone_ol(kimlik: str) -> None:
    """Kullanıcının İLK bağlantısı açılınca çağrılır."""
    if _pubsub is None:
        return
    try:
        await _pubsub.subscribe(kanal(kimlik))
    except Exception as e:
        logger.warning("Pub/Sub abonelik kurulamadi (%s): %s", kimlik, e)


async def abonelikten_cik(kimlik: str) -> None:
    """Kullanıcının SON bağlantısı kapanınca çağrılır."""
    if _pubsub is None:
        return
    try:
        await _pubsub.unsubscribe(kanal(kimlik))
    except Exception as e:
        logger.warning("Pub/Sub abonelik kapatilamadi (%s): %s", kimlik, e)


async def yayinla(kimlik: str, veri: dict) -> None:
    """Duyuru — BEST EFFORT.

    Yayın başarısız olursa mesaj KAYBOLMAZ: veritabanında duruyor ve alıcı
    bağlandığında `after` imleciyle onu çeker. Bu yüzden burada hata yutulur."""
    if _client is None:
        return
    try:
        await _client.publish(kanal(kimlik), json.dumps(veri, default=str))
    except Exception as e:
        logger.warning("Duyuru yayinlanamadi (mesaj yine de kayitli): %s", e)


async def _dinle() -> None:
    """Abone olunan kanallardan gelen duyuruları ilgili soketlere yazar."""
    assert _pubsub is not None
    while True:
        try:
            if _pubsub.connection is None:
                # Henüz kimse bağlanmadı → abone olunan kanal yok. Bu bir hata
                # değil, sıradan boşta durma hâli: redis-py bu durumda
                # "pubsub connection not set" fırlatır, onu log'a taşımanın anlamı yok.
                await asyncio.sleep(0.2)
                continue
            mesaj = await _pubsub.get_message(timeout=1.0)
            if mesaj is None:
                await asyncio.sleep(0)      # olay döngüsüne nefes aldır
                continue
            kanal_adi = mesaj.get("channel") or ""
            kimlik = kanal_adi.split("ws:user:")[-1]
            veri = json.loads(mesaj["data"])
            if _teslim is not None:
                await _teslim(kimlik, veri)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Redis düşse bile servis ayakta kalmalı: REST çalışmaya devam eder,
            # yalnız anlık teslim durur (yeniden bağlanınca fark çekilir).
            logger.warning("Pub/Sub dinleyici hatasi: %s", e)
            await asyncio.sleep(1)
