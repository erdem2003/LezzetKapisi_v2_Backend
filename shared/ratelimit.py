"""
Kullanıcı bazlı hız sınırı (#4) — Cache Redis üzerinde sabit pencere sayacı.

NEDEN VAR (NGINX'in limiti neden yetmiyor):
  gateway/nginx.conf'taki `limit_req` **IP başına** sayar. Aynı üniversite/kurum NAT'ı
  arkasındaki yüzlerce kullanıcı tek IP'den görünür → biri kotayı yer, diğerleri 503 alır.
  Tersi de doğru: tek kullanıcı 4G'ye geçip IP değiştirerek kotayı sıfırlar.
  Yani IP limiti KABA bir kalkan; "bir hesap kaç yorum yazabilir" sorusunun cevabı değil.

  Bu modül sayacı **token'daki `sub`** üzerinde tutar → hesap bazlı. NGINX'in limiti
  KALKMAZ; bu İKİNCİ katmandır (kimliksiz trafiği hâlâ nginx eler).

NEDEN SABİT PENCERE (token bucket değil):
  Tek Redis komutuyla (INCR + ilk artışta EXPIRE) çalışır, ekstra durum tutmaz ve
  atomiktir. Token bucket daha yumuşak davranır ama Lua script ya da birden çok komut
  ister; bu ölçekte kazancı yok. Bilinen ödünü: pencere sınırında (ör. 59. ve 61. sn)
  kısa süreliğine 2x'e izin verebilir — kabul edilebilir.

FAIL-OPEN (bilinçli):
  Cache Redis erişilemezse istek GEÇER (sınır uygulanmaz). Gerekçe: bu kalkan
  kötüye kullanımı yavaşlatmak içindir, kimlik doğrulaması değil. Redis düştüğünde
  tüm yazma uçlarını 503'e çevirmek, saldırganın işini kolaylaştırırdı (küçük bir
  Redis kesintisi = tam kesinti). Kimlik/yetki kararları ASLA burada verilmez.

KULLANIM (uçta tek satır):
    from shared.ratelimit import rate_limit

    @router.post("/businesses/{id}/comment",
                 dependencies=[Depends(rate_limit("comment", limit=5, window_s=300))])

Anahtar biçimi: `rl:{scope}:{sub}` (Cache Redis, TTL = pencere).

ÖDÜL BONUSU (AdMob rewarded — shared/odul.py):
  Sınır aşıldığında, scope ödül destekliyorsa (`odul.BONUS_KAPSAMLARI`: chatbot, tts)
  `odul:bonus:{scope}:{sub}` bakiyesinden ATOMİK olarak bir kredi düşülür ve istek geçer
  (`X-Odul-Bonus: <kalan>`). Bakiye yoksa 429'a `X-Odul-Mumkun: 1` eklenir — mobil
  "reklam izle" kartını bu başlıkla gösterir; 429'un detail metni DEĞİŞMEZ (eski
  istemciler aynı mesajı görmeye devam eder).
  Bonus YALNIZ sınır aşıldığında harcanır: taban kota bitmeden kredi yakılmaz.
"""

import logging

from fastapi import Depends, HTTPException, Response

from shared import cache, odul
from shared.auth_dep import CurrentUser, get_current_user

log = logging.getLogger("ratelimit")


def _key(scope: str, sub: str) -> str:
    return f"rl:{scope}:{sub}"


async def hit(scope: str, sub: str, limit: int, window_s: int) -> "tuple[bool, int]":
    """Sayacı bir artırır. Döner: (izin_var_mi, kalan_hak).

    Redis yoksa/patlarsa (True, limit) → fail-open (bkz. modül başlığı).
    """
    client = cache.get_cache()
    if client is None:
        return True, limit

    key = _key(scope, sub)
    try:
        # pipeline: INCR + EXPIRE tek gidiş-dönüşte. EXPIRE her seferinde yazılmaz;
        # yalnızca sayaç 1 olduğunda (pencerenin ilk isteği) → pencere KAYMAZ.
        sayac = await client.incr(key)
        if sayac == 1:
            await client.expire(key, window_s)
    except Exception as e:
        log.warning("hiz siniri sayaci okunamadi (fail-open): %s", e)
        return True, limit

    return sayac <= limit, max(limit - sayac, 0)


async def kota_durumu(scope: str, sub: str, limit: int, window_s: int) -> "dict | None":
    """Sayacı ARTIRMADAN kalan hak ve pencerenin bitmesine kalan süre (Chef kota uyarısı).
    Redis yoksa None (fail-open: kota bilgisi yok, uyarı gösterilmez)."""
    client = cache.get_cache()
    if client is None:
        return None
    try:
        key = _key(scope, sub)
        sayac = int(await client.get(key) or 0)
        ttl = await client.ttl(key)
        # Ödül bonusu (kasa / reklam) ayrı bakiyede durur; ekranda "kalan" ile birlikte
        # gösterilsin diye okunur. Bonus taban kota bitince harcanır (rate_limit).
        bonus = int(await client.get(odul.bonus_key(scope, sub)) or 0)
    except Exception as e:
        log.warning("kota durumu okunamadi: %s", e)
        return None
    kalan = max(limit - sayac, 0)
    bonus = max(bonus, 0)
    return {"limit": limit, "kalan": kalan, "bonus": bonus, "toplam": kalan + bonus,
            "yenilenme_s": ttl if ttl and ttl > 0 else window_s}


async def _kalan_sure(scope: str, sub: str, window_s: int) -> int:
    """429'daki Retry-After: pencerenin GERÇEK kalan süresi (önceden hep tam pencere yazılıyordu)."""
    client = cache.get_cache()
    try:
        ttl = await client.ttl(_key(scope, sub)) if client is not None else -1
    except Exception:
        ttl = -1
    return ttl if ttl and ttl > 0 else window_s


def rate_limit(scope: str, limit: int, window_s: int, role: str | None = None,
               muaf_rol: tuple[str, ...] = ()):
    """Bir uca hesap bazlı hız sınırı takan FastAPI dependency üretir.

    scope : sayaç adı ("comment", "star", "report", "chatbot"...). Uçlar birbirinin
            kotasını yemesin diye AYRI tutulur.
    limit : pencere başına izin verilen istek sayısı.
    window_s: pencere uzunluğu (saniye).
    role  : verilirse rol de zorunlu kılınır (require_role'ün yaptığı iş).
    muaf_rol: bu rollerdeki hesaplar sayılmaz (ör. işletmenin menü fotoğrafı doğrulaması
            kullanıcı kotasına takılmasın).

    NEDEN ROL DE BURADA: bu dependency `get_current_user`ın YERİNE geçiyor; rol kontrolü
    ayrı bir dependency olarak kalsaydı uçta iki kimlik parametresi olur, biri unutulunca
    yetki kontrolü SESSİZCE düşerdi. Tek kapıdan geçmesi daha güvenli.

    Aşılırsa 429 + `Retry-After` başlığı döner (istemci ne zaman tekrar deneyeceğini bilsin).
    """

    async def checker(
        response: Response,
        user: CurrentUser = Depends(get_current_user),
    ) -> CurrentUser:
        if role is not None and user.role != role:
            raise HTTPException(status_code=403, detail="Bu işlem için yetkiniz yok.")
        if user.role in muaf_rol:
            return user
        izin, kalan = await hit(scope, user.user_id, limit, window_s)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(kalan)
        if not izin:
            odullu = scope in odul.BONUS_KAPSAMLARI
            if odullu:
                bonus_kalan = await odul.bonus_tuket(scope, user.user_id)
                if bonus_kalan is not None:
                    response.headers["X-Odul-Bonus"] = str(bonus_kalan)
                    return user
            # X-Hata-Kodu: mobil kota ekranını gateway'in 429'undan ayırt etsin (Chef v2 §19).
            basliklar = {"Retry-After": str(await _kalan_sure(scope, user.user_id, window_s)),
                         "X-Hata-Kodu": "kota_doldu"}
            if odullu:
                basliklar["X-Odul-Mumkun"] = "1"
            raise HTTPException(
                status_code=429,
                detail="Çok fazla istek gönderdin, lütfen biraz bekle.",
                headers=basliklar,
            )
        return user

    return checker
