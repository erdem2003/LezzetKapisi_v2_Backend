"""
Faz 11 — masa rezervasyonu (hafiza/faz11.md).

- Uygun saatler herkese açık (`GET /businesses/{id}/rezervasyon/uygun`), rezervasyon yalnız
  `user` rolüyle yapılır.
- Ayarları yalnız işletme sahibi değiştirir; istekleri onaylama/reddetme/geldi/gelmedi
  işletme sahibi ya da `rezervasyon` yetkili çalışan yapar.
- Çift rezervasyonu veritabanı engeller (EXCLUDE); buradaki hata eşlemesi yalnız mesaj için.
- Zamanlayıcı (hatırlatma + süresi dolan istek) `rezervasyon:zamanlayici` ZSET'inde; cekilis-worker
  okur ve `/internal/rezervasyon/zamanlayici` ucunu çağırır. ZADD commit'ten SONRA yapılır.
"""

import logging
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from shared import cache, event_bus
from shared.auth_dep import CurrentUser, require_role
from shared.internal_auth import require_internal_token

from services.business.db import get_pool
from services.business.repository import rezervasyon_repo as rr
from services.business.repository.rezervasyon_repo import RezHata, TR
from services.business.schemas import (
    RezAyarIn, RezAyarOut, RezIn, RezListeOut, RezMasaIn, RezMasaOut, RezOut, RezSlotOut, RezUygunOut,
)
from services.business.yetki import Yetkili, isletme_yetkisi

log = logging.getLogger("business")
router = APIRouter(prefix="/business-api", tags=["rezervasyon"])


def _hata(e: RezHata) -> HTTPException:
    return HTTPException(status_code=e.kod, detail=e.mesaj)


def _masa(m: dict | None) -> RezMasaOut | None:
    if not m:
        return None
    return RezMasaOut(masa_id=m["masa_id"], ad=m["ad"], koltuk=m["koltuk"], oturma=m["oturma"],
                      manzarali=m["manzarali"], alan_ad=m["alan_ad"], manzara=m["manzara"])


async def _push(tur: str, alici, baslik: str, govde: str, **ek) -> None:
    try:
        await event_bus.publish(event_bus.STREAM_PUSH, {
            "type": tur, "recipient_id": str(alici), "title": baslik, "body": govde,
            **{k: str(v) for k, v in ek.items()}})
    except Exception as e:                               # push best-effort; iş akışı sürer
        log.warning("rezervasyon bildirimi kuyruğa bırakılamadı: %s", e)


async def _zamanla(r: dict) -> None:
    """Hatırlatma (başlangıçtan 2 saat önce, en az 1 saat uzaktaysa) + süresi dolan istek."""
    uyeler = {}
    if r["baslangic"] - datetime.now(timezone.utc) > timedelta(minutes=60):
        uyeler[f"hatirlatma:{r['rez_id']}"] = (r["baslangic"] - timedelta(minutes=rr.HATIRLATMA_DK)).timestamp()
    if r["durum"] == "bekliyor":
        uyeler[f"sure:{r['rez_id']}"] = r["baslangic"].timestamp()
    if uyeler:
        await event_bus.get_queue().zadd(event_bus.REZ_ZAMANLAYICI_KEY, uyeler)


async def _salon_degisti(bid) -> None:
    await cache.delete(f"doluluk:{bid}")        # salonda "rezerve" görünümü değişebilir


def _saat(d: datetime) -> str:
    return d.astimezone(TR).strftime("%d.%m %H:%M")


# ---------------------------------------------------------------------------
# Ayarlar (yalnız işletme sahibi)
# ---------------------------------------------------------------------------
async def _ayar_out(bid: UUID, ayar: dict) -> RezAyarOut:
    pool = get_pool()
    masa = await pool.fetchval("SELECT count(*) FROM salon_masalar WHERE business_id = $1", bid)
    saat = await rr.acilis_saatleri(pool, bid)
    return RezAyarOut(**ayar, acilis_saati_var=bool(saat), masa_sayisi=masa)


@router.get("/rezervasyon/ayar", response_model=RezAyarOut)
async def ayar_oku(y: Yetkili = Depends(isletme_yetkisi("rezervasyon"))):
    return await _ayar_out(y.isletme_id, await rr.ayar_getir(get_pool(), y.isletme_id))


@router.put("/rezervasyon/ayar", response_model=RezAyarOut)
async def ayar_yaz(body: RezAyarIn, y: Yetkili = Depends(isletme_yetkisi())):
    if not y.sahip:
        raise HTTPException(status_code=403, detail="Rezervasyon ayarlarını yalnız işletme sahibi değiştirir.")
    degisen = body.model_dump(exclude_none=True)
    if degisen.get("aktif"):
        pool = get_pool()
        if not await pool.fetchval("SELECT count(*) FROM salon_masalar WHERE business_id = $1", y.isletme_id):
            raise HTTPException(status_code=409, detail="Önce salon düzeninde en az bir masa ekle.")
        if not await rr.acilis_saatleri(pool, y.isletme_id):
            raise HTTPException(status_code=409, detail="Önce işletme profilinde açılış saatlerini gir.")
    return await _ayar_out(y.isletme_id, await rr.ayar_kaydet(get_pool(), y.isletme_id, degisen))


# ---------------------------------------------------------------------------
# Herkese açık: uygun saatler
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/rezervasyon/uygun", response_model=RezUygunOut)
async def uygun(business_id: UUID, tarih: date, kisi: int = Query(2, ge=1, le=20),
                manzara: bool = False, saat: datetime | None = None):
    """Seçilen günün slotları. `saat` verilirse o slottaki tüm boş masalar da döner
    ("başka masa" / "salonda göster" için). Cache yok: hesap tek günlük ve ucuz; bayat
    "uygun" göstermek kullanıcıya boşuna 409 yaşatırdı."""
    pool = get_pool()
    ayar = await rr.ayar_getir(pool, business_id)
    if not ayar["aktif"]:
        return RezUygunOut(**{k: ayar[k] for k in ("aktif", "otomatik_onay", "sure_dk", "iptal_son_dk",
                                                    "max_kisi", "max_gun")}, slotlar=[])
    sl = await rr.gun_slotlari(pool, business_id, tarih, kisi, manzara, ayar=ayar)
    en_yakin = None if any(s["uygun"] for s in sl) else await rr.en_yakin_uygun(pool, business_id, tarih, kisi, manzara)
    masalar = []
    if saat is not None:
        hedef = next((s for s in sl if s["baslangic"] == saat), None)
        masalar = [_masa(m) for m in (hedef["_bos"] if hedef else [])]
    return RezUygunOut(
        **{k: ayar[k] for k in ("aktif", "otomatik_onay", "sure_dk", "iptal_son_dk", "max_kisi", "max_gun")},
        slotlar=[RezSlotOut(baslangic=s["baslangic"], bitis=s["bitis"], uygun=s["uygun"],
                            masa_sayisi=s["masa_sayisi"], oneri=_masa(s["oneri"])) for s in sl],
        en_yakin=en_yakin, uygun_masalar=masalar)


# ---------------------------------------------------------------------------
# Kullanıcı
# ---------------------------------------------------------------------------
@router.post("/businesses/{business_id}/rezervasyon", response_model=RezOut, status_code=201)
async def olustur(business_id: UUID, body: RezIn, user: CurrentUser = Depends(require_role("user"))):
    try:
        r = await rr.olustur(get_pool(), business_id, UUID(user.user_id),
                             rr.YeniRez(kisi=body.kisi, baslangic=body.baslangic, ad=body.ad,
                                        masa_id=body.masa_id, notu=body.notu, manzara=body.manzara))
    except RezHata as e:
        raise _hata(e)
    await _zamanla(r)
    await _salon_degisti(business_id)
    onayli = r["durum"] == "onayli"
    await _push(event_bus.EVENT_PUSH_REZ_YENI, business_id,
                "Yeni rezervasyon" if onayli else "Onay bekleyen rezervasyon",
                f"{r['ad']} · {r['kisi']} kişi · {_saat(r['baslangic'])} · {r['masa_ad']}",
                rez_id=r["rez_id"])
    return RezOut(**r)


@router.get("/rezervasyonlarim", response_model=list[RezOut])
async def rezervasyonlarim(user: CurrentUser = Depends(require_role("user"))):
    return [RezOut(**r) for r in await rr.kullanici_listesi(get_pool(), UUID(user.user_id))]


@router.delete("/rezervasyonlarim/{rez_id}", response_model=RezOut)
async def iptal(rez_id: UUID, user: CurrentUser = Depends(require_role("user"))):
    try:
        r = await rr.kullanici_iptal(get_pool(), UUID(user.user_id), rez_id)
    except RezHata as e:
        raise _hata(e)
    await event_bus.get_queue().zrem(event_bus.REZ_ZAMANLAYICI_KEY, f"hatirlatma:{rez_id}", f"sure:{rez_id}")
    await _salon_degisti(r["business_id"])
    await _push(event_bus.EVENT_PUSH_REZ_IPTAL, r["business_id"], "Rezervasyon iptal edildi",
                f"{r['ad']} · {r['kisi']} kişi · {_saat(r['baslangic'])} iptal edildi", rez_id=rez_id)
    return RezOut(**r)


# ---------------------------------------------------------------------------
# İşletme / yetki: rezervasyon
# ---------------------------------------------------------------------------
@router.get("/rezervasyonlar", response_model=RezListeOut)
async def isletme_listesi(gun: date | None = None, y: Yetkili = Depends(isletme_yetkisi("rezervasyon"))):
    gun = gun or datetime.now(TR).date()
    liste = await rr.isletme_listesi(get_pool(), y.isletme_id, gun)
    sayan = [r for r in liste if r["durum"] in ("bekliyor", "onayli", "geldi", "gelmedi")]
    return RezListeOut(
        gun=gun, toplam=len(sayan), bekliyor=sum(r["durum"] == "bekliyor" for r in liste),
        kisi=sum(r["kisi"] for r in sayan if r["durum"] != "gelmedi"),
        gelmedi=sum(r["durum"] == "gelmedi" for r in liste),
        rezervasyonlar=[RezOut(**r) for r in liste])


_KARAR_METNI = {
    "onayla": ("Rezervasyonun onaylandı", "{isletme} · {saat} · {kisi} kişi · masa {masa}"),
    "reddet": ("Rezervasyonun kabul edilmedi", "{isletme} · {saat} için yer ayrılamadı."),
}


@router.post("/rezervasyonlar/{rez_id}/{islem}", response_model=RezOut)
async def karar(rez_id: UUID, islem: str, y: Yetkili = Depends(isletme_yetkisi("rezervasyon"))):
    if islem not in rr.GECISLER:
        raise HTTPException(status_code=404, detail="Bilinmeyen işlem.")
    try:
        r = await rr.karar(get_pool(), y.isletme_id, rez_id, islem, y.kullanici_id)
    except RezHata as e:
        raise _hata(e)
    await _salon_degisti(y.isletme_id)
    if islem == "reddet":
        await event_bus.get_queue().zrem(event_bus.REZ_ZAMANLAYICI_KEY, f"hatirlatma:{rez_id}", f"sure:{rez_id}")
    if islem == "geldi":
        from services.business.routers.doluluk import _yazma_sonrasi      # oran + saatlik örnek
        await _yazma_sonrasi(y.isletme_id, "masa_dolu")
    if islem in _KARAR_METNI:
        b, g = _KARAR_METNI[islem]
        await _push(event_bus.EVENT_PUSH_REZ_KARAR, r["user_id"], b,
                    g.format(isletme=r["business_name"], saat=_saat(r["baslangic"]), kisi=r["kisi"],
                             masa=r["masa_ad"] or "-"),
                    rez_id=rez_id, business_id=r["business_id"])
    return RezOut(**r)


@router.patch("/rezervasyonlar/{rez_id}", response_model=RezOut)
async def masa_degistir(rez_id: UUID, body: RezMasaIn, y: Yetkili = Depends(isletme_yetkisi("rezervasyon"))):
    try:
        r = await rr.masa_degistir(get_pool(), y.isletme_id, rez_id, body.masa_id)
    except RezHata as e:
        raise _hata(e)
    await _salon_degisti(y.isletme_id)
    return RezOut(**r)


# ---------------------------------------------------------------------------
# İç: zamanlayıcı (cekilis-worker çağırır)
# ---------------------------------------------------------------------------
@router.post("/internal/rezervasyon/zamanlayici", dependencies=[Depends(require_internal_token)])
async def zamanlayici(uye: str):
    """Her durumda 200: uygulanamayan üye (iptal edilmiş, zaten onaylanmış…) no-op sayılır,
    worker ZSET'ten düşürür. Yalnız 5xx tekrar denenir."""
    tur, _, rid = uye.partition(":")
    if tur not in ("hatirlatma", "sure"):
        return {"islendi": False}
    try:
        rez_id = UUID(rid)
    except ValueError:
        return {"islendi": False}
    r = await rr.zamanlayici(get_pool(), tur, rez_id)
    if r is None:
        return {"islendi": False}
    if tur == "hatirlatma":
        await _push(event_bus.EVENT_PUSH_REZ_HATIRLATMA, r["user_id"], f"{r['business_name']} · 2 saat kaldı",
                    f"{_saat(r['baslangic'])} · {r['kisi']} kişi · masa {r['masa_ad'] or '-'}",
                    rez_id=rez_id, business_id=r["business_id"])
    else:
        await _salon_degisti(r["business_id"])
        await _push(event_bus.EVENT_PUSH_REZ_KARAR, r["user_id"], "Rezervasyon isteğin yanıtlanmadı",
                    f"{r['business_name']} · {_saat(r['baslangic'])} isteği zamanında onaylanmadı.",
                    rez_id=rez_id, business_id=r["business_id"])
    return {"islendi": True}
