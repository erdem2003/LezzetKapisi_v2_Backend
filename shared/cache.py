"""
Cache — Redis (CACHE Redis) yardımcıları.

İki ayrı Redis vardır (docker-compose): cache (allkeys-lru) ve queue (noeviction+AOF).
Bu modül CACHE Redis'ine bağlanır. Kuyruğun aksine burada veri KAYBOLABİLİR (LRU ile
atılır ya da Redis hiç ayakta olmayabilir) — o yüzden desen **cache-aside**:
    miss → kaynaktan (DB) üret → cache'e yaz → dön.

Best-effort: cache erişilemezse İSTEK PATLAMAZ; sessizce kaynağa düşülür. Bu yüzden
get/set tüm Redis hatalarını yutar (event_bus'taki "birincil işi engelleme" felsefesi).

Kullanım (okuyan servis):
  - açılışta:  await init_cache(settings.redis_cache_url)     # FastAPI lifespan
  - oku:       data = await get_json(key)                     # miss/hata → None
  - yaz:       await set_json(key, data, ttl=...)             # saniye cinsinden TTL
  - kapanışta: await close_cache()

Bağlantı TEMBEL açılır (from_url ilk komutta bağlanır): cache Redis o an erişilemezse
bile servis AYAĞA KALKAR (init_cache ping atmaz).

Not: queue gibi bu da birden çok servis paylaşacağı için shared/ altında — ortak tuğla.
"""

import json
import logging

import redis.asyncio as redis

log = logging.getLogger(__name__)

_client: "redis.Redis | None" = None


async def init_cache(url: str) -> "redis.Redis":
    """Cache Redis istemcisini kurar (uygulama açılışında, lifespan). Ping ATMAZ."""
    global _client
    if _client is not None:
        return _client
    _client = redis.from_url(url, decode_responses=True)
    return _client


def get_cache() -> "redis.Redis | None":
    """Açık istemciyi döner (kurulmadıysa None — cache olmadan da çalışılabilir)."""
    return _client


async def close_cache() -> None:
    """Uygulama kapanırken bağlantıyı bırakır."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def get_json(key: str):
    """Cache'ten JSON okur. Miss veya HERHANGİ bir Redis hatasında None döner (best-effort)."""
    client = _client
    if client is None:
        return None
    try:
        raw = await client.get(key)
    except Exception as e:  # cache erişilemez → miss gibi davran, isteği bozma
        log.warning("cache get başarısız (key=%s): %s", key, e)
        return None
    # F4: gözlem çıktısı artık print DEĞİL, yapılandırılmış log (JSON + request_id).
    # print konteynerde toplanabilir ama seviyesi/alanı olmadığı için filtrelenemiyordu;
    # ayrıca Windows konsolunda cp1254 kodlama hatasına açıktı.
    if raw is not None:
        log.debug("cache hit", extra={"cache_key": key, "cache": "hit"})
        return json.loads(raw)
    log.debug("cache miss", extra={"cache_key": key, "cache": "miss"})
    return None


async def set_json(key: str, value, ttl: int) -> None:
    """Cache'e JSON yazar (ttl saniye). Hata olursa yutar (best-effort)."""
    client = _client
    if client is None:
        return
    try:
        await client.set(key, json.dumps(value, ensure_ascii=False), ex=ttl) # Time to live
    except Exception as e:
        log.warning("cache set başarısız (key=%s): %s", key, e)


async def delete(*keys: str) -> None:
    """Bir/birkaç anahtarı siler (invalidation için). Hata olursa yutar."""
    client = _client
    if client is None or not keys:
        return
    try:
        await client.delete(*keys)
    except Exception as e:
        log.warning("cache delete başarısız (keys=%s): %s", keys, e)
