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
import time

import redis.asyncio as redis

log = logging.getLogger(__name__)

_client: "redis.Redis | None" = None


async def init_cache(url: str) -> "redis.Redis":
    """Cache Redis istemcisini kurar (uygulama açılışında, lifespan). Ping ATMAZ."""
    global _client
    if _client is not None:
        return _client
    _client = redis.from_url(
        url,
        decode_responses=True,
        # ⚠️ TIMEOUT'LAR ŞART — #40 yük testi bunu ORTAYA ÇIKARDI.
        # Timeout'suz kurulunca, Redis düştüğünde bağlantı denemesi TCP zaman aşımına
        # kadar (30+ sn) asılıyordu. Modülün "best-effort, hata yutulur" sözü kâğıt
        # üzerinde doğru ama İŞE YARAMIYORDU: hata gelmiyordu ki yutulsun — istek
        # 30 saniye bekleyip düşüyordu. Ölçümde /geo/cities'in tamamen kilitlendiği
        # (p95 30.086 ms, %100 hata) böyle görüldü.
        socket_connect_timeout=1,     # bağlanamıyorsa 1 sn'de vazgeç
        socket_timeout=2,             # komut yanıtı 2 sn'yi geçmesin
        retry_on_timeout=False,       # tekrar deneme: gecikmeyi katlar, faydası yok
    )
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


# --- Devre kesici (#40 yük testinin bulgusu) --------------------------------
#
# SORUN: cache Redis düştüğünde HER istek Redis'e bağlanmayı yeniden deniyordu.
# Timeout'lar eklendikten sonra bile her istek ~1-2 saniye kaybediyordu; 20
# eşzamanlı kullanıcıda /geo/cities'in p50'si 2.022 ms'ye çıktı (normalde 56 ms).
#
# Yani modülün "best-effort, cache düşse de çalışır" sözü DOĞRUYDU ama YETMİYORDU:
# istek başarılı oluyordu, sadece 40 kat yavaş. Bir CACHE kesintisinin TAM kesintiye
# dönüşmesi, `shared/ratelimit.py`'nin fail-open gerekçesinde uyardığı şeyin ta kendisi.
#
# ÇÖZÜM: arka arkaya birkaç hatadan sonra devreyi AÇ ve bir süre Redis'e hiç dokunma.
# Devre açıkken cache "boş" gibi davranır (miss) → istek doğrudan DB'ye gider, kayıp yok.
# Süre dolunca TEK bir deneme yapılır; başarılıysa devre kapanır.
#
# NEDEN KÜTÜPHANE DEĞİL: bu 20 satır. Bir devre kesici kütüphanesi (pybreaker vb.)
# yeni bir bağımlılık ve yapılandırma yüzeyi getirirdi; kazancı yok.

_ARDISIK_HATA_SINIRI = 3      # bu kadar üst üste hatadan sonra devre açılır
_DEVRE_ACIK_SANIYE = 10.0     # devre bu süre boyunca kapalı kalır (Redis'e dokunulmaz)

_ardisik_hata = 0
_devre_acilma_zamani = 0.0


def _devre_acik() -> bool:
    """Devre açıksa (Redis'e dokunulmamalıysa) True."""
    if _devre_acilma_zamani == 0.0:
        return False
    if time.monotonic() - _devre_acilma_zamani < _DEVRE_ACIK_SANIYE:
        return True
    return False   # süre doldu → bir deneme hakkı (yarı-açık)


def _basarili() -> None:
    global _ardisik_hata, _devre_acilma_zamani
    if _ardisik_hata or _devre_acilma_zamani:
        log.info("cache devresi kapandi (Redis yeniden erisilebilir)")
    _ardisik_hata = 0
    _devre_acilma_zamani = 0.0


def _basarisiz() -> None:
    global _ardisik_hata, _devre_acilma_zamani
    _ardisik_hata += 1
    if _ardisik_hata >= _ARDISIK_HATA_SINIRI and _devre_acilma_zamani == 0.0:
        _devre_acilma_zamani = time.monotonic()
        log.warning(
            "cache devresi ACILDI: %d ardisik hata. %.0f sn boyunca cache atlanacak "
            "(istekler dogrudan DB'ye gidecek).",
            _ardisik_hata, _DEVRE_ACIK_SANIYE,
        )
    elif _devre_acilma_zamani:
        # Yari-acik denemede yine patladi → sayaci yeniden baslat
        _devre_acilma_zamani = time.monotonic()


def devre_durumu() -> dict:
    """Gözlem için: devre açık mı, kaç ardışık hata var."""
    return {"acik": _devre_acik(), "ardisik_hata": _ardisik_hata}


async def get_json(key: str):
    """Cache'ten JSON okur. Miss veya HERHANGİ bir Redis hatasında None döner (best-effort)."""
    client = _client
    if client is None or _devre_acik():
        return None          # devre açık → Redis'e HİÇ dokunma, miss gibi davran
    try:
        raw = await client.get(key)
    except Exception as e:  # cache erişilemez → miss gibi davran, isteği bozma
        _basarisiz()
        log.warning("cache get başarısız (key=%s): %s", key, e)
        return None
    _basarili()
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
    if client is None or _devre_acik():
        return
    try:
        await client.set(key, json.dumps(value, ensure_ascii=False), ex=ttl) # Time to live
    except Exception as e:
        _basarisiz()
        log.warning("cache set başarısız (key=%s): %s", key, e)
    else:
        _basarili()


async def delete(*keys: str) -> None:
    """Bir/birkaç anahtarı siler (invalidation için). Hata olursa yutar."""
    client = _client
    if client is None or not keys:
        return
    if _devre_acik():
        # Devre açıkken silme DENENMEZ. Bu bir ödün: Redis geri geldiğinde bayat
        # anahtarlar kısa süre orada kalabilir. Ama Redis ZATEN erişilemez olduğu
        # için silme yine başarısız olurdu — devre yalnızca BEKLEMEYİ ortadan
        # kaldırıyor, yeni bir bayatlık yaratmıyor. Emniyet kemeri: her anahtarın
        # TTL'i var (60-300 sn), yani bayatlık kendiliğinden sona erer.
        return
    try:
        await client.delete(*keys)
    except Exception as e:
        _basarisiz()
        log.warning("cache delete başarısız (keys=%s): %s", keys, e)
    else:
        _basarili()
