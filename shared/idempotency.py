"""
Idempotency-Key (#44) — aynı yazma isteğinin iki kez işlenmesini önler.

NEDEN VAR: kötü ağda mobil isteği gönderir, yanıtı alamaz, kullanıcı düğmeye tekrar
basar. Sunucu iki isteği de görür ve İKİ YORUM yazılır. Kullanıcı hatası değil, ağ
gerçeği. İstemci her yazma için bir anahtar üretir; sunucu ilk yanıtı saklar ve aynı
anahtar tekrar gelirse **ilk yanıtı** döner.

PROJEYLE TUTARLI: "idempotent recompute" fikri bu depoda zaten var (Rating Worker aynı
event'i iki kez işlese de sonuç değişmiyor). Bu modül aynı garantiyi **yazma yoluna**
taşıyor.

ANAHTARI KİM ÜRETİR: İSTEMCİ. Sunucu üretseydi "aynı istek" diye bir kavram olmazdı —
tekrar denemenin ilk denemeyle aynı olduğunu yalnız istemci bilebilir.

NEDEN REDIS, DB DEĞİL: kayıt kısa ömürlü (24 saat) ve tek amacı tekrarı yakalamak.
Kalıcı bir tabloya yazmak, temizlenmesi gereken yeni bir tablo doğururdu.
Cache Redis kullanılıyor (queue değil): bu veri KAYBOLABİLİR — kaybolursa en kötü
ihtimalle bir tekrar yakalanmaz, iş durmaz.

FAIL-OPEN (bilinçli): Redis erişilemezse istek NORMAL işlenir. Gerekçe hız sınırıyla
aynı: bu bir kolaylık katmanıdır, kimlik/yetki kararı değil. Redis kesintisinde tüm
yazma uçlarını 503'e çevirmek küçük bir kesintiyi tam kesintiye dönüştürürdü.

AYNI ANDA GELEN İKİ İSTEK: `SET NX` ile ilk gelen "işleniyor" damgasını koyar; ikincisi
o damgayı görürse **409** alır ("aynı istek işleniyor, birazdan tekrar dene"). Yanıtı
beklemek daha zarif olurdu ama uzun tutulan bir bağlantı + kilit yönetimi demekti;
bitirme ölçeğinde 409 dürüst ve yeterli.

KULLANIM (uçta):
    from shared.idempotency import idempotent

    @router.post("/businesses/{id}/comment", response_model=CommentOut)
    async def add_comment(..., idem: Idem = Depends(idempotent("comment"))):
        if (onceki := await idem.onceki_yanit()) is not None:
            return onceki
        row = await repo.add_comment(...)
        await idem.kaydet(dict(row))
        return dict(row)
"""

import json
import logging

from fastapi import Depends, Header, HTTPException

from shared import cache
from shared.auth_dep import CurrentUser, get_current_user

log = logging.getLogger("idempotency")

# 24 saat: mobilin tekrar denemesi saniyeler icinde olur; 24 saat comert ama ucuz
# (anahtar basina birkac yuz byte) ve "dun ayni anahtari kullandim" durumunu da kapatir.
TTL_SANIYE = 24 * 60 * 60

# Isleniyor damgasi: ilk istek bitene kadar duran gecici deger.
_ISLENIYOR = "__isleniyor__"

# Anahtar uzunlugu siniri: istemci UUID gonderiyor (36); 200 comert bir tavan.
# Sinirsiz birakmak, Redis'e istege bagli buyuklukte anahtar yazdirmak olurdu.
MAX_ANAHTAR = 200


def _key(scope: str, sub: str, anahtar: str) -> str:
    # sub DA anahtara giriyor: iki kullanici ayni UUID'yi uretse bile (ya da biri
    # digerinin anahtarini tahmin etse) birbirinin yanitini goremesin.
    return f"idem:{scope}:{sub}:{anahtar}"


class Idem:
    """Uca enjekte edilen yardimci. Anahtar yoksa hepsi no-op olur (ozellik istege bagli)."""

    def __init__(self, redis_key: str | None):
        self._key = redis_key

    @property
    def aktif(self) -> bool:
        return self._key is not None

    async def onceki_yanit(self) -> dict | None:
        """Bu anahtarla daha once donulmus yanit (varsa)."""
        if self._key is None:
            return None
        client = cache.get_cache()
        if client is None:
            return None
        try:
            ham = await client.get(self._key)
        except Exception as e:
            log.warning("idempotency okunamadi (fail-open): %s", e)
            return None
        if ham is None or ham == _ISLENIYOR:
            return None
        try:
            return json.loads(ham)
        except json.JSONDecodeError:
            return None

    async def kaydet(self, yanit: dict) -> None:
        """Yaniti sakla ki ayni anahtar tekrar gelirse AYNISI donulsun."""
        if self._key is None:
            return
        client = cache.get_cache()
        if client is None:
            return
        try:
            await client.set(self._key, json.dumps(yanit, default=str), ex=TTL_SANIYE)
        except Exception as e:
            log.warning("idempotency yaniti kaydedilemedi: %s", e)

    async def birak(self) -> None:
        """Islem BASARISIZ olduysa damgayi kaldir — kullanici tekrar deneyebilsin.

        Bu satir atlanirsa basarisiz bir istek, ayni anahtarla yapilan gecerli bir
        yeniden denemeyi 24 saat boyunca 409'a mahkum ederdi."""
        if self._key is None:
            return
        client = cache.get_cache()
        if client is None:
            return
        try:
            await client.delete(self._key)
        except Exception:
            pass


def idempotent(scope: str):
    """Bir yazma ucuna Idempotency-Key desteği takan FastAPI dependency üretir.

    scope: uçlar birbirinin anahtarını görmesin diye ("comment", "star"...).
    Başlık GÖNDERİLMEZSE özellik sessizce devre dışı kalır — eski istemciler kırılmaz.
    """

    async def dep(
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: CurrentUser = Depends(get_current_user),
    ) -> Idem:
        if not idempotency_key:
            return Idem(None)
        if len(idempotency_key) > MAX_ANAHTAR:
            raise HTTPException(status_code=400, detail="Idempotency-Key çok uzun.")

        key = _key(scope, user.user_id, idempotency_key)
        client = cache.get_cache()
        if client is None:
            return Idem(None)   # fail-open

        try:
            # SET NX: yalnizca anahtar YOKSA yazar. Yazabildiysek bu ilk istek.
            ilk_mi = await client.set(key, _ISLENIYOR, ex=TTL_SANIYE, nx=True)
        except Exception as e:
            log.warning("idempotency damgasi konulamadi (fail-open): %s", e)
            return Idem(None)

        if not ilk_mi:
            try:
                mevcut = await client.get(key)
            except Exception:
                mevcut = None
            if mevcut == _ISLENIYOR:
                # Ayni istek SU AN isleniyor. Yaniti beklemek yerine durustce soyluyoruz.
                raise HTTPException(
                    status_code=409,
                    detail="Aynı istek şu anda işleniyor. Birazdan tekrar dene.",
                )
        return Idem(key)

    return dep
