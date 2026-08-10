"""
Geo uçları — /geo/*  (coğrafi referans: il + ilçe)

  GET /geo/cities            → 81 il (plaka + ad)
  GET /geo/districts?plate=  → o ilin ilçeleri

PUBLIC: token gerektirmez (statik referans veri). Kişiselleştirmedeki il/ilçe
dropdown'ları bunları çeker.

CACHE: İl/ilçe neredeyse hiç değişmeyen STATİK veri → Redis'te uzun TTL ile
cache-aside deseniyle tutulur (shared/cache.py):
    önce cache'e bak → HIT ise dön; MISS ise DB'den çek → cache'e yaz → dön.
Cache best-effort'tur: Redis düşse bile uçlar DB'den cevap vermeye devam eder.
"""

from fastapi import APIRouter, Query

from shared import cache

from services.business.db import get_pool
from services.business.repository import geo_repo
from services.business.schemas import CityOut, DistrictOut

router = APIRouter(prefix="/geo", tags=["geo"])

# --- Cache anahtarları + TTL --------------------------------------------------
# Statik veri; uzun TTL. TTL yine de var ki seed güncellenirse en fazla bu süre
# sonra tazelensin (ayrıca yeni seed sonrası cache.delete ile elle de düşürülebilir).
_CITIES_KEY = "geo:cities"
_GEO_TTL = 7 * 24 * 60 * 60   # 7 gün (saniye)


def _districts_key(plate: str) -> str:
    return f"geo:districts:{plate}"


@router.get("/cities", response_model=list[CityOut])
async def cities():
    cached = await cache.get_json(_CITIES_KEY)
    if cached is not None:                       # cache HIT → DB'ye hiç gitme
        return cached

    rows = await geo_repo.list_cities(get_pool())
    data = [dict(r) for r in rows]
    await cache.set_json(_CITIES_KEY, data, _GEO_TTL)
    return data


@router.get("/districts", response_model=list[DistrictOut])
async def districts(plate: str = Query(min_length=1, max_length=2, description="Plaka kodu, ör. 06")):
    key = _districts_key(plate)
    cached = await cache.get_json(key)
    if cached is not None:                       # cache HIT
        return cached

    rows = await geo_repo.list_districts(get_pool(), plate)
    data = [dict(r) for r in rows]
    await cache.set_json(key, data, _GEO_TTL)
    return data
