"""
Ödüllü reklam (AdMob rewarded) — hak defteri Cache Redis'te.

NEDEN DB DEĞİL, CACHE REDIS:
  Ödül hakları kalıcı bir varlık değil; hepsi 24 saatte kendiliğinden biten sayaçlar
  (bonus kredi, günlük sayaç, 24 saatlik analiz kilidi). Bunları okuyan asıl taraf
  `shared/ratelimit.py` — sınır aşıldığında "bonus var mı" diye soruyor. Sayaçlar zaten
  aynı Redis'te (`rl:{scope}:{sub}`) dururken ödülü user_db'ye koymak, her 429 anında
  chatbot'un user servisine HTTP atması demekti (yeni bir servis bağımlılığı).
  Kalıcı bir tabloya yazmak ayrıca temizlenmesi gereken yeni bir tablo doğururdu.

  BİLİNEN ÖDÜN: cache Redis `allkeys-lru` — bellek dolarsa bir bonus anahtarı atılabilir.
  Kaybedilen şey en fazla bir reklamın ödülü (para değil, 24 saatlik kredi); kabul edildi.

FAIL KURALI (ratelimit ile aynı felsefe, iki yöne ayrılır):
  - Hak VERME / okuma: Redis yoksa `OdulSistemiYok` → uç 503 döner. Hak veremeyeceğimiz
    hâlde "verildi" demek kullanıcıyı kandırmak olurdu; SSV tarafında 503 ayrıca
    Google'ın callback'i yeniden denemesini sağlar (tekrar denemenin gerçekten işe
    yaradığı tek durum).
  - Hak TÜKETME (rate_limit içinden): Redis yoksa zaten sınır fail-open çalışır, bonusa
    hiç bakılmaz. Bonusun kendisi bir sınır değil, sınırın üstüne eklenen bir izindir.

ANAHTARLAR (hepsi Cache Redis):
  odul:bonus:{scope}:{sub}             bonus kredi (scope = rate_limit scope adıyla AYNI:
                                       "chatbot", "tts") — TTL 24 saat
  odul:gun:{tur}:{sub}:{YYYYMMDD}      o gün kaç kez ödül alındı (İstanbul takvim günü)
  odul:analiz:{sub}:{business_id}      yorum analizi açık mı — TTL 24 saat
  odul:islem:{transaction_id}          aynı reklam gösterimi ikinci kez ödül vermesin
                                       (SET NX mantığı) — TTL 7 gün

ATOMİKLİK: hak verme tek bir Lua betiği. Ayrı komutlarla (EXISTS → GET → INCR → SET)
yazılsaydı aynı transaction_id ile eşzamanlı gelen iki istek (SSV'nin yeniden denemesi
+ istemci talebi) iki kez ödül alabilirdi; günlük sayaç da aynı yarışa açıktı.
"""

import base64
import logging
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs
from uuid import UUID

from shared import cache

log = logging.getLogger("odul")

# --- Ödül tanımları ----------------------------------------------------------
TURLER = ("chatbot", "tts", "gunluk_kasa", "yorum_analizi",
          # 2026-12-01 reklam genişletmesi: fotoğrafla arama, karar turu, menü yorum analizi.
          "foto_ara", "karar", "menu_analizi")
# Hedef kimliği isteyen (24 saatlik kilit açan) türler.
KILIT_TURLERI = ("yorum_analizi", "menu_analizi")

# rate_limit'in bonusla aşılabilen scope'ları. Adlar services/chatbot/routers/chatbot.py'deki
# SOHBET_LIMITI="chatbot" ve TTS_LIMITI="tts" ile BİREBİR aynı olmak zorunda: ratelimit
# bonusu `odul:bonus:{scope}:{sub}` ile arar.
BONUS_KAPSAMLARI = ("chatbot", "tts", "foto_ara", "karar_create")

# Hangi tür hangi kapsama kaç kredi yükler.
_BONUS_MIKTARI: dict[str, dict[str, int]] = {
    "chatbot": {"chatbot": 3},            # 2026-12-07: reklam +3 soru (kasa +5)
    "tts": {"tts": 10},
    "gunluk_kasa": {"chatbot": 5, "tts": 5},
    "foto_ara": {"foto_ara": 5},          # fotoğrafla yemek tanıma: +5 deneme
    "karar": {"karar_create": 10},        # "Nerede yesek?": +10 tur
}

# Tür başına günlük en fazla kaç ödül — None: SINIRSIZ.
# Kullanıcı kararı (2026-09-30): "insanlar istediği kadar reklam izleyebilsin". İlk tasarımda
# günde 5 (kasa 1) tavan vardı; kaldırıldı. Sınırsızlığın ekonomik dayanağı: canlıda ödül
# YALNIZ Google'ın imzalı SSV'siyle verilir, yani her kredi gerçekten tamamlanmış (gelir
# getiren) bir gösterimin karşılığıdır. Sayaç yine tutulur (istatistik), yalnız reddetmez.
# Tavan geri istenirse sayı yazmak yeter; Lua ve durum ucu ikisini de destekliyor.
GUNLUK_SINIR: dict[str, int | None] = {
    "chatbot": None,
    "tts": None,
    "gunluk_kasa": None,
    "yorum_analizi": None,
    "foto_ara": None,
    "karar": None,
    "menu_analizi": None,
}

BONUS_TTL = 24 * 60 * 60
ANALIZ_TTL = 24 * 60 * 60
ISLEM_TTL = 7 * 24 * 60 * 60
# Günlük sayaç bir günden biraz uzun yaşar: anahtar zaten tarihi taşıdığı için
# ertesi gün yeni anahtara geçilir; TTL yalnız çöpün kendiliğinden temizlenmesi için.
_GUN_TTL = 2 * 24 * 60 * 60

# Türkiye 2016'dan beri kalıcı UTC+3 (yaz saati yok). ZoneInfo yerine sabit ofset:
# python:3.12-slim imajında tzdata garantisi yok ve Windows'ta ZoneInfo ek paket ister.
ISTANBUL = timezone(timedelta(hours=3), "Europe/Istanbul")


class OdulSistemiYok(Exception):
    """Cache Redis erişilemiyor — hak verilemez/okunamaz (uç 503'e çevirir)."""


class GunlukSinirDoldu(Exception):
    """Bu tür için bugünkü ödül hakkı bitti (uç 429'a çevirir)."""


# --- Anahtar üreticileri -----------------------------------------------------
def bonus_key(scope: str, sub: str) -> str:
    return f"odul:bonus:{scope}:{sub}"


def gun_key(tur: str, sub: str, gun: str | None = None) -> str:
    return f"odul:gun:{tur}:{sub}:{gun or bugun()}"


def analiz_key(sub: str, business_id: str) -> str:
    return f"odul:analiz:{sub}:{business_id}"


def menu_analiz_key(sub: str, menu_id: str) -> str:
    return f"odul:menu_analiz:{sub}:{menu_id}"


def _kilit_key(tur: str, sub: str, hedef_id: str) -> str:
    return analiz_key(sub, hedef_id) if tur == "yorum_analizi" else menu_analiz_key(sub, hedef_id)


def islem_key(transaction_id: str) -> str:
    return f"odul:islem:{transaction_id}"


def bugun() -> str:
    """İstanbul takvim günü (YYYYMMDD). UTC'de kesseydik, gece 00:00-03:00 arasında
    izlenen reklam 'dün'e yazılırdı ve günlük kasa kullanıcının gözünde yanlış saatte açılırdı."""
    return datetime.now(ISTANBUL).strftime("%Y%m%d")


def _istemci():
    client = cache.get_cache()
    if client is None:
        raise OdulSistemiYok("cache redis kurulmamis")
    return client


# --- Hak verme ---------------------------------------------------------------
# KEYS[1]=islem  KEYS[2]=gunluk sayac  KEYS[3..]=hedef anahtarlar
# ARGV[1]=gunluk sinir (-1: sinirsiz)  ARGV[2]=islem ttl  ARGV[3]=gun ttl
# ARGV[4..]=her hedef icin (miktar, ttl) cifti; miktar 0 -> SET 1 (kilit acma)
# Donus: 1 verildi · 0 ayni islem daha once islendi · -1 gunluk sinir dolu
_HAK_VER_LUA = """
if redis.call('EXISTS', KEYS[1]) == 1 then return 0 end
local n = tonumber(redis.call('GET', KEYS[2]) or '0')
local sinir = tonumber(ARGV[1])
if sinir >= 0 and n >= sinir then return -1 end
redis.call('INCR', KEYS[2])
redis.call('EXPIRE', KEYS[2], ARGV[3])
redis.call('SET', KEYS[1], '1', 'EX', ARGV[2])
for i = 3, #KEYS do
  local miktar = tonumber(ARGV[4 + (i - 3) * 2])
  local ttl = ARGV[5 + (i - 3) * 2]
  if miktar == 0 then
    redis.call('SET', KEYS[i], '1', 'EX', ttl)
  else
    redis.call('INCRBY', KEYS[i], miktar)
    redis.call('EXPIRE', KEYS[i], ttl)
  end
end
return 1
"""


async def hak_ver(sub: str, tur: str, hedef_id: str | None, islem_id: str) -> bool:
    """Ödülü verir. Döner: True verildi · False aynı işlem zaten işlenmiş (idempotent).

    Aynı reklam gösterimi (SSV yeniden denemesi, istemcinin çift tıklaması) ikinci kez
    geldiğinde HATA değil `False` döner: çağıran için "ödül zaten hesabında" demektir.

    Günlük sınırı aşan istek işlemi İŞARETLEMEZ: reddedilen bir işlem yarın yeniden
    denendiğinde "zaten işlendi" sanılmasın.

    Bonus TTL'i her yüklemede 24 saate yenilenir (bakiyenin tamamı için). Kredi başına
    ayrı süre tutmak sıralı küme ister; "son reklamdan 24 saat sonra biter" kullanıcıya
    anlatması en kolay kural.
    """
    if tur not in TURLER:
        raise ValueError(f"tanimsiz odul turu: {tur}")

    hedefler: list[tuple[str, int, int]] = []     # (anahtar, miktar, ttl)
    if tur in KILIT_TURLERI:
        if not hedef_id:
            raise ValueError(f"{tur} icin hedef_id zorunlu")
        hedefler.append((_kilit_key(tur, sub, str(hedef_id)), 0, ANALIZ_TTL))
    else:
        for scope, miktar in _BONUS_MIKTARI[tur].items():
            hedefler.append((bonus_key(scope, sub), miktar, BONUS_TTL))

    keys = [islem_key(islem_id), gun_key(tur, sub)] + [k for k, _, _ in hedefler]
    sinir = GUNLUK_SINIR[tur]
    args: list = [-1 if sinir is None else sinir, ISLEM_TTL, _GUN_TTL]
    for _, miktar, ttl in hedefler:
        args += [miktar, ttl]

    client = _istemci()
    try:
        sonuc = int(await client.eval(_HAK_VER_LUA, len(keys), *keys, *args))
    except Exception as e:
        log.warning("odul verilemedi (redis): %s", e)
        raise OdulSistemiYok(str(e)) from e

    if sonuc == -1:
        raise GunlukSinirDoldu(tur)
    return sonuc == 1


# --- Hak tüketme (rate_limit içinden) ----------------------------------------
# Donus: kalan bonus (>=0) ya da -1 (bonus yok). GET+DECR tek betikte: iki eszamanli
# istek son krediyi ikisi birden harcayamasin (DECR sonrasi <0 kontrolu + geri INCR
# de olurdu ama arada ucuncu bir okuyucu negatif bakiye gorebilirdi).
_TUKET_LUA = """
local v = tonumber(redis.call('GET', KEYS[1]) or '0')
if v <= 0 then return -1 end
return redis.call('DECR', KEYS[1])
"""


async def bonus_tuket(scope: str, sub: str) -> int | None:
    """Bir bonus kredi düşer. Döner: kalan kredi · None (bonus yok ya da Redis yok).

    Redis hatası None'a çevrilir → çağıran (ratelimit) 429'u olduğu gibi döner.
    Bonus bir izin genişletmesidir; okunamıyorsa genişletme yapılmaz, taban sınır geçerli."""
    client = cache.get_cache()
    if client is None:
        return None
    try:
        kalan = int(await client.eval(_TUKET_LUA, 1, bonus_key(scope, sub)))
    except Exception as e:
        log.warning("odul bonusu okunamadi: %s", e)
        return None
    return None if kalan < 0 else kalan


# --- Durum -------------------------------------------------------------------
async def durum(sub: str) -> dict:
    """Kullanıcının ödül durumu — mobilin "reklam izle" kartlarını çizdiği tek gövde.

    Tek MGET: altı anahtar tek gidiş-dönüşte (ekran her açılışta bunu soruyor)."""
    client = _istemci()
    gun = bugun()
    keys = [
        bonus_key("chatbot", sub),
        bonus_key("tts", sub),
        gun_key("chatbot", sub, gun),
        gun_key("tts", sub, gun),
        gun_key("yorum_analizi", sub, gun),
        gun_key("gunluk_kasa", sub, gun),
        bonus_key("foto_ara", sub),
        bonus_key("karar_create", sub),
        gun_key("foto_ara", sub, gun),
        gun_key("karar", sub, gun),
        gun_key("menu_analizi", sub, gun),
    ]
    try:
        degerler = await client.mget(keys)
    except Exception as e:
        log.warning("odul durumu okunamadi: %s", e)
        raise OdulSistemiYok(str(e)) from e
    (b_chat, b_tts, g_chat, g_tts, g_analiz, g_kasa,
     b_foto, b_karar, g_foto, g_karar, g_menu) = (int(v or 0) for v in degerler)

    def kalan(tur: str, kullanilan: int) -> "int | None":
        sinir = GUNLUK_SINIR[tur]
        return None if sinir is None else max(sinir - kullanilan, 0)   # None: sınırsız

    return {
        "chatbot": {"bonus": max(b_chat, 0), "gunluk_kalan": kalan("chatbot", g_chat)},
        "tts": {"bonus": max(b_tts, 0), "gunluk_kalan": kalan("tts", g_tts)},
        "yorum_analizi": {"gunluk_kalan": kalan("yorum_analizi", g_analiz)},
        "gunluk_kasa": {"acilabilir": GUNLUK_SINIR["gunluk_kasa"] is None
                        or g_kasa < GUNLUK_SINIR["gunluk_kasa"]},
        "foto_ara": {"bonus": max(b_foto, 0), "gunluk_kalan": kalan("foto_ara", g_foto)},
        "karar": {"bonus": max(b_karar, 0), "gunluk_kalan": kalan("karar", g_karar)},
        "menu_analizi": {"gunluk_kalan": kalan("menu_analizi", g_menu)},
        # Bugün alınan ödül sayısı (tüm türler). Mobil SSV'yi bu sayının artmasından anlar:
        # sınırsız türlerde (gunluk_kalan=None) ve kilit açan türlerde başka alan değişmiyordu.
        "bugun_toplam": g_chat + g_tts + g_analiz + g_kasa + g_foto + g_karar + g_menu,
    }


async def menu_analiz_bitisi(sub: str, menu_id: str) -> datetime | None:
    """Menü yorum analizi bu kullanıcıya açıksa bitiş anı, değilse None (analiz_bitisi ile aynı kural)."""
    return await _kilit_bitisi(menu_analiz_key(sub, menu_id))


async def analiz_bitisi(sub: str, business_id: str) -> datetime | None:
    """Yorum analizi bu kullanıcıya açıksa bitiş anı (İstanbul saati), değilse None.

    TTL okunur (anahtarın değeri değil): bitiş zamanını ayrıca saklamak, TTL ile
    çelişebilecek ikinci bir doğruluk kaynağı yaratırdı."""
    return await _kilit_bitisi(analiz_key(sub, business_id))


async def _kilit_bitisi(anahtar: str) -> datetime | None:
    client = _istemci()
    try:
        ttl = await client.ttl(anahtar)
    except Exception as e:
        log.warning("analiz kilidi okunamadi: %s", e)
        raise OdulSistemiYok(str(e)) from e
    if ttl is None or ttl <= 0:        # -2 anahtar yok · -1 TTL'siz (olmamalı) → kilitli
        return None
    return (datetime.now(ISTANBUL) + timedelta(seconds=ttl)).replace(microsecond=0)


# --- Google AdMob Server-Side Verification -----------------------------------
SSV_ANAHTAR_URL = "https://www.gstatic.com/admob/reward/verifier-keys.json"
_ANAHTAR_TTL = 24 * 60 * 60

# key_id (str) → PEM. Süreç belleğinde: anahtarlar nadiren döner ve her callback'te
# gstatic'e gitmek hem gecikme hem dış bağımlılık olurdu.
_anahtarlar: dict[str, str] = {}
_anahtar_zamani = 0.0


class SsvGecersiz(Exception):
    """İmza/biçim doğrulanamadı (uç 400'e çevirir)."""


async def _anahtarlari_cek() -> dict[str, str]:
    """Google'ın doğrulama anahtarlarını çeker. Testte monkeypatch edilir (ağa çıkılmaz)."""
    import httpx     # yalnız SSV yolunda gerekir; business bu modülü httpx'e dokunmadan kullanır

    async with httpx.AsyncClient(timeout=5.0) as http:
        resp = await http.get(SSV_ANAHTAR_URL)
        resp.raise_for_status()
        veri = resp.json()
    return {str(k["keyId"]): k["pem"] for k in veri.get("keys", []) if "pem" in k}


async def _anahtar(key_id: str) -> str | None:
    """key_id'nin PEM'i. Önbellekte yoksa BİR kez yeniden çeker: Google anahtarı
    döndürdüğünde 24 saat beklemeden yeni anahtar tanınsın."""
    global _anahtarlar, _anahtar_zamani
    taze = time.monotonic() - _anahtar_zamani < _ANAHTAR_TTL
    if taze and key_id in _anahtarlar:
        return _anahtarlar[key_id]
    try:
        _anahtarlar = await _anahtarlari_cek()
        _anahtar_zamani = time.monotonic()
    except Exception as e:
        log.warning("ssv anahtarlari cekilemedi: %s", e)
        raise OdulSistemiYok(str(e)) from e
    return _anahtarlar.get(key_id)


def _b64_web(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


async def ssv_dogrula(ham_sorgu: str) -> dict[str, str]:
    """AdMob SSV callback'ini doğrular; geçerliyse sorgu parametrelerini döner.

    İMZALANAN İÇERİK: sorgu dizgisinde `signature=`'dan ÖNCEKİ kısım, HAM hâliyle
    (URL-decode EDİLMEDEN). Google `signature` ve `key_id`'yi her zaman sona koyar.
    Parametreleri çözüp yeniden birleştirmek imzayı bozar (kodlama farkı) — bu yüzden
    çağıran uç `request.url.query` değil ASGI scope'undaki ham baytı verir.

    İmza: web-safe base64, DER kodlu ECDSA P-256 / SHA-256."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    konum = ham_sorgu.find("&signature=")
    if konum <= 0:
        raise SsvGecersiz("signature parametresi yok")
    icerik = ham_sorgu[:konum]
    parametreler = {k: v[0] for k, v in parse_qs(ham_sorgu, keep_blank_values=True).items()}

    imza, key_id = parametreler.get("signature"), parametreler.get("key_id")
    if not imza or not key_id:
        raise SsvGecersiz("signature/key_id eksik")

    pem = await _anahtar(key_id)
    if pem is None:
        raise SsvGecersiz(f"bilinmeyen key_id: {key_id}")

    try:
        acik_anahtar = serialization.load_pem_public_key(pem.encode())
        acik_anahtar.verify(_b64_web(imza), icerik.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError) as e:
        raise SsvGecersiz(f"imza dogrulanamadi: {type(e).__name__}") from e
    return parametreler


def custom_data_coz(custom_data: str) -> tuple[str, str | None] | None:
    """`"{tur}"` ya da `"yorum_analizi:{business_id}"` → (tur, hedef_id). Bozuksa None.

    hedef_id UUID biçiminde olmak zorunda: Redis anahtarına giriyor ve business
    tarafı aynı anahtarı UUID'nin kanonik yazımıyla arıyor."""
    tur, _, hedef = (custom_data or "").partition(":")
    if tur not in TURLER:
        return None
    if tur in KILIT_TURLERI:
        try:
            return tur, str(UUID(hedef))
        except ValueError:
            return None
    return tur, None
