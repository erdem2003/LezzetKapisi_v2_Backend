"""
Faz 10 — işletme içi yetki: işletme sahibi ya da yetkili çalışanı.

Kimlik token'dan (role + `biz` claim), yetki business_db'deki `calisanlar` satırından gelir.
Yetki token'a gömülmedi: işletme bir yetkiyi geri aldığında çalışanın yeni token alması
beklenmesin, bir sonraki istekte etkili olsun. Satır cache Redis'te 60 sn tutulur ve her
değişiklikte silinir (cache düşükse doğrudan DB).
"""

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException

from shared import cache
from shared.auth_dep import CurrentUser, require_roles

from services.business.db import get_pool
from services.business.repository import doluluk_repo as dr

YETKILER = ("kayit", "masa_durum", "masa_duzen", "rapor", "rezervasyon")
_CACHE_TTL = 60


def calisan_cache_anahtari(calisan_id: str) -> str:
    return f"calisan:yetki:{calisan_id}"


@dataclass
class Yetkili:
    isletme_id: UUID
    kullanici_id: UUID          # kayıtlarda "yapan" (sahip ya da çalışan)
    sahip: bool
    yetkiler: tuple[str, ...]


async def _calisan_satiri(calisan_id: str) -> dict | None:
    anahtar = calisan_cache_anahtari(calisan_id)
    satir = await cache.get_json(anahtar)
    if satir is None:
        r = await dr.calisan(get_pool(), UUID(calisan_id))
        if r is None:
            return None
        satir = {"business_id": str(r["business_id"]), "yetkiler": list(r["yetkiler"])}
        await cache.set_json(anahtar, satir, _CACHE_TTL)
    return satir


async def yetkili_getir(user: CurrentUser, sd_serbest: bool = False) -> Yetkili:
    if user.role == "business":
        return Yetkili(UUID(user.user_id), UUID(user.user_id), True, YETKILER)
    if user.sifre_degismeli and not sd_serbest:
        raise HTTPException(status_code=403, detail="Önce geçici şifreni değiştirmelisin.")
    satir = await _calisan_satiri(user.user_id)
    # Token'daki işletme ile kayıt uyuşmalı (kimlik silinip başka yere bağlanamaz ama savunma).
    if satir is None or satir["business_id"] != user.isletme_id:
        raise HTTPException(status_code=403, detail="Bu işletmenin çalışanı değilsin.")
    return Yetkili(UUID(satir["business_id"]), UUID(user.user_id), False, tuple(satir["yetkiler"]))


def isletme_yetkisi(yetki: str | None = None, sd_serbest: bool = False):
    """Sahip her şeyi yapar; çalışan yalnız verilen yetkiyle. yetki=None → yalnız bağlılık.
    sd_serbest: geçici şifreyle de okunabilir (yalnız `calisan/ben` — ilk giriş karşılaması)."""
    async def dep(user: CurrentUser = Depends(require_roles("business", "employee"))) -> Yetkili:
        y = await yetkili_getir(user, sd_serbest)
        if yetki and yetki not in y.yetkiler:
            raise HTTPException(status_code=403, detail="Bu işlem için işletmen sana yetki vermedi.")
        return y
    return dep
