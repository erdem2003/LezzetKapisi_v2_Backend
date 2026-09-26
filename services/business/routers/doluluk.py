"""
Faz 10 — çalışan hesapları, anlık doluluk, salon (masa/koltuk), sakinleşince haber ver, rapor.

Yetki modeli (services/business/yetki.py): işletme sahibi her şeyi yapar; çalışan yalnız
işletmenin verdiği yetkiyle (kayit · masa_durum · masa_duzen · rapor). Çalışanı yalnız
sahip yönetir.

Herkese açık okuma (`GET /businesses/{id}/doluluk`) giriş istemez: "gitmeden önce bil"
sinyali; masalar da açıktır (kullanıcı kararı). 5 sn cache: 10 sn'de bir soran ekranlar
için veritabanını korur, her yazma anahtarı siler.

Kapsam sınırı: ödeme yok, sipariş içeriği yok, rezervasyon yok (RAKIP_ANALIZI §5).
"""

import logging
from datetime import date, datetime, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query

from shared import cache, event_bus
from shared.auth_dep import CurrentUser, get_current_user, require_role
from shared.internal_token import internal_headers
from shared.config import BaseConfig
from shared.jwt_utils import decode_access_token

from services.business.config import settings
from services.business.db import get_pool
from services.business.repository import doluluk_repo as dr
from services.business.schemas import (
    AlanGuncelleIn, AlanIn, AlanOut, BenOut, CalisanGuncelleIn, CalisanOlusturIn, CalisanOut, CalisanSifreIn, DolulukOlayIn,
    DolulukOut, HaberVerIn, KapasiteIn, MasaDurumIn, MasaGuncelleIn, MasaIn, MasaOut, RaporOut,
)
from services.business.yetki import Yetkili, calisan_cache_anahtari, isletme_yetkisi

log = logging.getLogger("business")
router = APIRouter(prefix="/business-api", tags=["doluluk"])

_DOLULUK_TTL = 5
_TR = ZoneInfo("Europe/Istanbul")


def _doluluk_anahtari(bid) -> str:
    return f"doluluk:{bid}"


# ---------------------------------------------------------------------------
# Çalışanlar (yalnız işletme sahibi)
# ---------------------------------------------------------------------------
async def _auth(method: str, yol: str, **kw) -> httpx.Response:
    async with httpx.AsyncClient(timeout=25) as c:        # Render uyanma payı
        return await c.request(method, f"{settings.auth_service_url}{yol}",
                               headers=internal_headers(), **kw)


async def _profil_sart(bid: UUID) -> None:
    if not await dr.isletme_var_mi(get_pool(), bid):
        raise HTTPException(status_code=409, detail="Önce işletme profilini oluşturmalısın.")


@router.post("/calisanlar", response_model=CalisanOut, status_code=201)
async def calisan_olustur(body: CalisanOlusturIn, user: CurrentUser = Depends(require_role("business"))):
    """İki servisli oluşturma: önce auth'ta kimlik, sonra burada bağ + yetki. İkinci adım
    patlarsa kimlik geri silinir (telafi) — öksüz, girişi olan ama işletmesiz hesap kalmaz."""
    bid = UUID(user.user_id)
    await _profil_sart(bid)
    try:
        r = await _auth("POST", "/auth/internal/calisan",
                        json={"email": body.email, "password": body.sifre, "isletme_id": str(bid)})
    except httpx.HTTPError as e:
        log.warning("auth iç çağrısı başarısız: %s", e)
        raise HTTPException(status_code=503, detail="Hesap şu an açılamıyor, biraz sonra dene.")
    if r.status_code == 409:
        raise HTTPException(status_code=409, detail="Bu e-posta zaten kullanılıyor.")
    if r.status_code != 201:
        raise HTTPException(status_code=503, detail="Hesap şu an açılamıyor, biraz sonra dene.")
    calisan_id = UUID(r.json()["id"])
    try:
        return await dr.calisan_ekle(get_pool(), calisan_id, bid, body.ad.strip(),
                                     body.email.lower(), sorted(set(body.yetkiler)))
    except Exception:
        log.exception("çalışan satırı yazılamadı, kimlik geri alınıyor")
        try:
            await _auth("DELETE", f"/auth/internal/calisan/{calisan_id}", params={"isletme_id": str(bid)})
        except httpx.HTTPError:
            log.error("TELAFİ BAŞARISIZ: öksüz çalışan kimliği %s", calisan_id)
        raise HTTPException(status_code=503, detail="Hesap şu an açılamıyor, biraz sonra dene.")


@router.get("/calisanlar", response_model=list[CalisanOut])
async def calisan_listesi(user: CurrentUser = Depends(require_role("business"))):
    return await dr.calisanlar(get_pool(), UUID(user.user_id))


@router.patch("/calisanlar/{calisan_id}", response_model=CalisanOut)
async def calisan_guncelle(calisan_id: UUID, body: CalisanGuncelleIn,
                           user: CurrentUser = Depends(require_role("business"))):
    r = await dr.calisan_guncelle(get_pool(), UUID(user.user_id), calisan_id,
                                  body.ad.strip() if body.ad else None,
                                  sorted(set(body.yetkiler)) if body.yetkiler is not None else None)
    if r is None:
        raise HTTPException(status_code=404, detail="Çalışan bulunamadı.")
    await cache.delete(calisan_cache_anahtari(str(calisan_id)))   # yetki bir sonraki istekte etkili
    return r


@router.post("/calisanlar/{calisan_id}/sifre", status_code=204)
async def calisan_sifre(calisan_id: UUID, body: CalisanSifreIn,
                        user: CurrentUser = Depends(require_role("business"))):
    if await dr.calisan(get_pool(), calisan_id) is None:
        raise HTTPException(status_code=404, detail="Çalışan bulunamadı.")
    r = await _auth("POST", f"/auth/internal/calisan/{calisan_id}/sifre",
                    params={"isletme_id": user.user_id}, json={"password": body.sifre})
    if r.status_code == 404:
        raise HTTPException(status_code=404, detail="Çalışan bulunamadı.")
    if r.status_code != 204:
        raise HTTPException(status_code=503, detail="Şifre şu an sıfırlanamadı.")


@router.delete("/calisanlar/{calisan_id}", status_code=204)
async def calisan_sil(calisan_id: UUID, user: CurrentUser = Depends(require_role("business"))):
    """Önce kimlik (auth: giriş + eldeki token anında düşer), sonra bağ. Auth'a ulaşılamazsa
    hiçbir şey silinmez: yetkisi kalkmış ama girebilen hesap bırakılmaz."""
    bid = UUID(user.user_id)
    c = await dr.calisan(get_pool(), calisan_id)
    if c is None or c["business_id"] != bid:
        raise HTTPException(status_code=404, detail="Çalışan bulunamadı.")
    try:
        r = await _auth("DELETE", f"/auth/internal/calisan/{calisan_id}", params={"isletme_id": str(bid)})
    except httpx.HTTPError:
        r = None
    if r is None or r.status_code != 204:
        raise HTTPException(status_code=503, detail="Çalışan şu an silinemedi, biraz sonra dene.")
    await dr.calisan_sil(get_pool(), bid, calisan_id)
    await cache.delete(calisan_cache_anahtari(str(calisan_id)))


@router.get("/calisan/ben", response_model=BenOut)
async def ben(y: Yetkili = Depends(isletme_yetkisi(sd_serbest=True))):
    pool = get_pool()
    ad = await pool.fetchval("SELECT business_name FROM businesses WHERE business_id = $1", y.isletme_id)
    if ad is None:
        raise HTTPException(status_code=409, detail="Önce işletme profilini oluşturmalısın.")
    kendi = None if y.sahip else (await dr.calisan(pool, y.kullanici_id) or {}).get("ad")
    return BenOut(isletme_id=y.isletme_id, isletme_adi=ad, sahip=y.sahip, ad=kendi,
                  yetkiler=list(y.yetkiler))


# ---------------------------------------------------------------------------
# Yazma yardımcıları
# ---------------------------------------------------------------------------
async def _yazma_sonrasi(bid: UUID, tur: str) -> DolulukOut:
    """Cache sil, güncel durumu hesapla, popüler saat örneği ekle, gerekirse aboneleri uyar."""
    pool = get_pool()
    await cache.delete(_doluluk_anahtari(bid))
    d = await dr.durum(pool, bid)
    if d["oran"] is not None:
        await dr.saatlik_ornek(pool, bid, d["oran"])
        if tur in dr.AZALTAN:
            aboneler = await dr.tetiklenen_aboneler(pool, bid, d["oran"], d["kuyruk"])
            if aboneler:
                ad = await pool.fetchval("SELECT business_name FROM businesses WHERE business_id = $1", bid)
                for uid in aboneler:
                    try:
                        await event_bus.publish(event_bus.STREAM_PUSH, {
                            "type": event_bus.EVENT_PUSH_DOLULUK_SAKIN,
                            "recipient_id": str(uid),
                            "title": f"{ad} şu an sakin",
                            "body": f"Doluluk %{round(d['oran'] * 100)} — boş yer var, kuyruk yok.",
                            "business_id": str(bid),
                        })
                    except Exception as e:
                        log.warning("sakin bildirimi kuyruğa bırakılamadı: %s", e)
    return DolulukOut(**d)


# ---------------------------------------------------------------------------
# Doluluk sayaçları (yetki: kayit) + kapasite (masa_duzen)
# ---------------------------------------------------------------------------
@router.post("/doluluk/olay", response_model=DolulukOut)
async def doluluk_olay(body: DolulukOlayIn, y: Yetkili = Depends(isletme_yetkisi("kayit"))):
    await _profil_sart(y.isletme_id)
    pool = get_pool()
    async with pool.acquire() as conn, conn.transaction():
        await dr.olay_ekle(conn, y.isletme_id, y.kullanici_id, body.tur, body.adet)
    return await _yazma_sonrasi(y.isletme_id, body.tur)


@router.post("/doluluk/geri-al", response_model=DolulukOut)
async def doluluk_geri_al(y: Yetkili = Depends(isletme_yetkisi("kayit"))):
    """Kişinin son 5 dk'daki son sayaç kaydını geri alır; geri alınacak kayıt yoksa 404."""
    async with get_pool().acquire() as conn, conn.transaction():
        tur = await dr.geri_al(conn, y.isletme_id, y.kullanici_id)
    if tur is None:
        raise HTTPException(status_code=404, detail="Geri alınacak kayıt yok (son 5 dakika).")
    return await _yazma_sonrasi(y.isletme_id, "geri_al")


@router.put("/doluluk/kapasite", response_model=DolulukOut)
async def kapasite(body: KapasiteIn, y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    await _profil_sart(y.isletme_id)
    await dr.kapasite_ayarla(get_pool(), y.isletme_id, body.kapasite)
    return await _yazma_sonrasi(y.isletme_id, "kapasite")


# ---------------------------------------------------------------------------
# Salon (düzen: masa_duzen · durum: masa_durum)
# ---------------------------------------------------------------------------
@router.get("/salon", response_model=DolulukOut)
async def salon(y: Yetkili = Depends(isletme_yetkisi())):
    """Kendi işletmesinin güncel hâli (cache'siz: yetkili ekranı yazdığını hemen görmeli)."""
    await _profil_sart(y.isletme_id)
    return DolulukOut(**await dr.durum(get_pool(), y.isletme_id))


@router.post("/salon/alanlar", response_model=AlanOut, status_code=201)
async def alan_ekle(body: AlanIn, y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    """Kat ya da bölüm. Manzara (deniz/orman/…) keşifte filtre ve rozet olur."""
    await _profil_sart(y.isletme_id)
    try:
        a = await dr.alan_ekle(get_pool(), y.isletme_id, {**body.model_dump(), "ad": body.ad.strip()})
    except ValueError:
        raise HTTPException(status_code=409, detail=f"En fazla {dr.ALAN_SINIRI} kat/bölüm eklenebilir.")
    if a is None:
        raise HTTPException(status_code=409, detail="Bu adda bir kat/bölüm zaten var.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))
    return a


@router.patch("/salon/alanlar/{alan_id}", response_model=AlanOut)
async def alan_guncelle(alan_id: UUID, body: AlanGuncelleIn,
                        y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    try:
        a = await dr.alan_guncelle(get_pool(), y.isletme_id, alan_id, body.model_dump())
    except dr.YerlesimHatasi as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError:
        raise HTTPException(status_code=409, detail="Bu adda bir kat/bölüm zaten var.")
    if a is None:
        raise HTTPException(status_code=404, detail="Kat/bölüm bulunamadı.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))
    return a


@router.delete("/salon/alanlar/{alan_id}", status_code=204)
async def alan_sil(alan_id: UUID, y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    try:
        ok = await dr.alan_sil(get_pool(), y.isletme_id, alan_id)
    except ValueError:
        raise HTTPException(status_code=409, detail="Önce bu kattaki/bölümdeki masaları taşı ya da sil.")
    if not ok:
        raise HTTPException(status_code=404, detail="Kat/bölüm bulunamadı.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))


@router.post("/salon/masalar", response_model=MasaOut, status_code=201)
async def masa_ekle(body: MasaIn, y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    await _profil_sart(y.isletme_id)
    try:
        m = await dr.masa_ekle(get_pool(), y.isletme_id, body.model_dump())
    except LookupError:
        raise HTTPException(status_code=404, detail="Kat/bölüm bulunamadı.")
    except dr.YerlesimHatasi as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError:
        raise HTTPException(status_code=409, detail=f"En fazla {dr.MASA_SINIRI} masa eklenebilir.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))
    return m


@router.patch("/salon/masalar/{masa_id}", response_model=MasaOut)
async def masa_guncelle(masa_id: UUID, body: MasaGuncelleIn,
                        y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    try:
        m = await dr.masa_guncelle(get_pool(), y.isletme_id, masa_id, body.model_dump())
    except LookupError:
        raise HTTPException(status_code=404, detail="Kat/bölüm bulunamadı.")
    except dr.YerlesimHatasi as e:
        raise HTTPException(status_code=409, detail=str(e))
    if m is None:
        raise HTTPException(status_code=404, detail="Masa bulunamadı.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))
    return m


@router.delete("/salon/masalar/{masa_id}", status_code=204)
async def masa_sil(masa_id: UUID, y: Yetkili = Depends(isletme_yetkisi("masa_duzen"))):
    from services.business.repository.rezervasyon_repo import masada_gelecek_var
    if await masada_gelecek_var(get_pool(), masa_id):
        raise HTTPException(status_code=409, detail="Bu masada yaklaşan rezervasyon var; önce başka masaya taşı ya da iptal et.")
    if not await dr.masa_sil(get_pool(), y.isletme_id, masa_id):
        raise HTTPException(status_code=404, detail="Masa bulunamadı.")
    await cache.delete(_doluluk_anahtari(y.isletme_id))


@router.put("/salon/masalar/{masa_id}/durum", response_model=DolulukOut)
async def masa_durum(masa_id: UUID, body: MasaDurumIn,
                     y: Yetkili = Depends(isletme_yetkisi("masa_durum"))):
    pool = get_pool()
    async with pool.acquire() as conn, conn.transaction():
        m = await dr.masa_durum(conn, y.isletme_id, masa_id, y.kullanici_id, body.durum, body.dolu_koltuk)
    if m is None:
        raise HTTPException(status_code=404, detail="Masa bulunamadı.")
    return await _yazma_sonrasi(y.isletme_id, f"masa_{body.durum}")


# ---------------------------------------------------------------------------
# Herkese açık okuma + sakinleşince haber ver
# ---------------------------------------------------------------------------
def _istege_bagli_kullanici(authorization: str | None) -> str | None:
    """Giriş zorunlu değil; varsa "abone misin" alanı için kimlik okunur."""
    if authorization and authorization.startswith("Bearer "):
        p = decode_access_token(authorization[7:].strip(), BaseConfig)
        return p["user_id"] if p else None
    return None


@router.get("/businesses/{business_id}/doluluk", response_model=DolulukOut)
async def doluluk(business_id: UUID, authorization: str | None = Header(default=None)):
    pool = get_pool()
    anahtar = _doluluk_anahtari(business_id)
    veri = await cache.get_json(anahtar)
    if veri is None:
        if not await dr.isletme_var_mi(pool, business_id):
            raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
        d = DolulukOut(**await dr.durum(pool, business_id))
        veri = d.model_dump(mode="json")
        await cache.set_json(anahtar, veri, _DOLULUK_TTL)
    uid = _istege_bagli_kullanici(authorization)
    if uid:
        veri = {**veri, "abone": await dr.abone_mi(pool, business_id, UUID(uid))}
    return veri


@router.post("/businesses/{business_id}/doluluk/haber-ver", status_code=204)
async def haber_ver(business_id: UUID, body: HaberVerIn, user: CurrentUser = Depends(get_current_user)):
    pool = get_pool()
    if not await dr.isletme_var_mi(pool, business_id):
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
    await dr.abone_ol(pool, business_id, UUID(user.user_id), body.esik)


@router.delete("/businesses/{business_id}/doluluk/haber-ver", status_code=204)
async def haber_verme(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    await dr.abonelikten_cik(get_pool(), business_id, UUID(user.user_id))


# ---------------------------------------------------------------------------
# Rapor (yetki: rapor)
# ---------------------------------------------------------------------------
@router.get("/doluluk/rapor", response_model=RaporOut)
async def rapor(gun: date | None = Query(None), y: Yetkili = Depends(isletme_yetkisi("rapor"))):
    gun = gun or datetime.now(timezone.utc).astimezone(_TR).date()
    pool = get_pool()
    r = await dr.rapor(pool, y.isletme_id, gun)
    adlar = await dr.calisan_adlari(pool, y.isletme_id)
    for k in r["kisi_bazinda"]:
        k["ad"] = "İşletme sahibi" if k["yapan_id"] == str(y.isletme_id) else adlar.get(k["yapan_id"], "Silinmiş çalışan")
    return RaporOut(gun=gun, **r)
