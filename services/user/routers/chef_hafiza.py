"""
Chef v2 kalıcı hafıza uçları (hafiza/chef-v2.md §23) — Defter + sohbet geçmişi.

Kullanıcı (JWT)                                     Chef (iç uç, internal token)
  GET    /user-api/chef/defter          (37·39·40)    GET  /internal/users/{id}/chef-baglam
  PUT    /user-api/chef/hafiza          rıza aç/kapa  POST /internal/users/{id}/chef-defter
  POST   /user-api/chef/defter          elle bilgi    POST /internal/users/{id}/chef-sohbet/{sid}/tur
  DELETE /user-api/chef/defter/{id}                   GET  /internal/users/{id}/chef-sohbet/{sid}
  GET    /user-api/chef/sohbetler?q=    geçmiş (37)
  GET    /user-api/chef/sohbetler/{sid} dönüş (38)
  DELETE /user-api/chef/sohbetler/{sid} kaydırıp sil
  DELETE /user-api/chef/hafiza          tümünü sil (39)

Rıza yoksa Chef'in yazma çağrıları no-op'tur (repository'de zorlanır); okuma boş döner.
"""

import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from shared.auth_dep import CurrentUser, get_current_user
from shared.internal_auth import require_internal_token

from services.user.db import get_pool
from services.user.repository import chef_hafiza_repo as ch
from services.user.schemas import (
    ChefBilgiIn, ChefBilgiOut, ChefDefterOut, ChefHafizaIn, ChefMesajOut, ChefSohbetOut,
    ChefTadimBilgiIn, ChefTurIn, ButceModu,
)

router = APIRouter(prefix="/user-api", tags=["chef-hafiza"])

_SOHBET_ID = r"^[0-9a-f]{32}$"
# Chef bağlamına eklenen Defter özeti: en fazla bu kadar madde (prompt şişmesin).
BAGLAM_MADDE = 12


async def _defter_out(user_id: UUID) -> ChefDefterOut:
    pool = get_pool()
    return ChefDefterOut(acik=await ch.hafiza_acik_mi(pool, user_id),
                         bilgiler=[ChefBilgiOut(**dict(r)) for r in await ch.defter(pool, user_id)])


# ---------------------------------------------------------------------------
# Kullanıcı uçları
# ---------------------------------------------------------------------------
@router.get("/chef/defter", response_model=ChefDefterOut)
async def defter_getir(user: CurrentUser = Depends(get_current_user)):
    """Defter (Figma 14): rıza durumu + Tadım'ın bildikleri + hassasiyetler."""
    return await _defter_out(UUID(user.user_id))


@router.put("/chef/hafiza", response_model=ChefDefterOut)
async def hafiza_ayarla(body: ChefHafizaIn, user: CurrentUser = Depends(get_current_user)):
    """Açık rıza ver/geri çek. Kapatmak mevcut kaydı SİLMEZ; silmek ayrı uç (DELETE)."""
    await ch.hafiza_ayarla(get_pool(), UUID(user.user_id), body.acik)
    return await _defter_out(UUID(user.user_id))


@router.post("/chef/defter", response_model=ChefBilgiOut, status_code=201)
async def bilgi_ekle(body: ChefBilgiIn, user: CurrentUser = Depends(get_current_user)):
    row = await ch.bilgi_ekle(get_pool(), UUID(user.user_id), body.tur, body.metin, "kullanici")
    return ChefBilgiOut(**dict(row))


@router.delete("/chef/defter/{bilgi_id}", status_code=204)
async def bilgi_sil(bilgi_id: UUID, user: CurrentUser = Depends(get_current_user)):
    if not await ch.bilgi_sil(get_pool(), UUID(user.user_id), bilgi_id):
        raise HTTPException(status_code=404, detail="Bu bilgi bulunamadı.")
    return Response(status_code=204)


@router.get("/chef/sohbetler", response_model=list[ChefSohbetOut])
async def sohbetler(q: str | None = Query(default=None, max_length=60),
                    limit: int = Query(30, ge=1, le=100),
                    user: CurrentUser = Depends(get_current_user)):
    rows = await ch.sohbetler(get_pool(), UUID(user.user_id), (q or "").strip() or None, limit)
    return [ChefSohbetOut(**dict(r)) for r in rows]


@router.get("/chef/sohbetler/{sohbet_id}", response_model=list[ChefMesajOut])
async def sohbet(sohbet_id: str = ..., user: CurrentUser = Depends(get_current_user)):
    if not re.match(_SOHBET_ID, sohbet_id):
        raise HTTPException(status_code=404, detail="Sohbet bulunamadı.")
    rows = await ch.sohbet_mesajlari(get_pool(), UUID(user.user_id), sohbet_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="Sohbet bulunamadı.")
    return [ChefMesajOut(**dict(r)) for r in rows]


@router.delete("/chef/sohbetler/{sohbet_id}", status_code=204)
async def sohbet_sil(sohbet_id: str, user: CurrentUser = Depends(get_current_user)):
    if not await ch.sohbet_sil(get_pool(), UUID(user.user_id), sohbet_id):
        raise HTTPException(status_code=404, detail="Sohbet bulunamadı.")
    return Response(status_code=204)


@router.delete("/chef/hafiza", status_code=204)
async def tumunu_sil(user: CurrentUser = Depends(get_current_user)):
    """Figma 39: Defter + tüm sohbetler + rıza kaydı. Geri alınamaz; mobil önce onay sorar."""
    await ch.tumunu_sil(get_pool(), UUID(user.user_id))
    return Response(status_code=204)


@router.get("/users/me/butce", response_model=ButceModu)
async def butce_getir(user: CurrentUser = Depends(get_current_user)):
    """#33 — Keşfet'teki "₺ Bütçe" hapı bunu okur."""
    return ButceModu(**await ch.butce(get_pool(), UUID(user.user_id)))


@router.put("/users/me/butce", response_model=ButceModu)
async def butce_ayarla(body: ButceModu, user: CurrentUser = Depends(get_current_user)):
    return ButceModu(**await ch.butce_ayarla(get_pool(), UUID(user.user_id), body.acik, body.ust_fiyat))


# ---------------------------------------------------------------------------
# Chef iç uçları — kimlik yolda; chatbot onu JWT'den koyar, model üretmez
# ---------------------------------------------------------------------------
ic = APIRouter(prefix="/user-api/internal/users/{user_id}", tags=["chef-hafiza-ic"],
               dependencies=[Depends(require_internal_token)])


@ic.get("/chef-baglam")
async def chef_baglam(user_id: UUID):
    """Her soruda Chef'in bağlamına eklenen kısa Defter özeti. Rıza yoksa bile kullanıcının
    ELLE girdiği hassasiyetler döner: alerjiyi bilip yok saymak tehlikeli olurdu."""
    pool = get_pool()
    durum = await ch.hafiza_durumu(pool, user_id)
    acik = bool(durum)
    bilgiler = [dict(r) for r in await ch.defter(pool, user_id)
                if acik or r["kaynak"] == "kullanici"][:BAGLAM_MADDE]
    butce = await ch.butce(pool, user_id)
    return {"acik": acik, "soruldu": durum is not None,
            "bilgiler": [{"tur": b["tur"], "metin": b["metin"]} for b in bilgiler],
            "butce": butce["ust_fiyat"] if butce["acik"] else None}


@ic.post("/chef-defter", status_code=204)
async def chef_bilgi_yaz(user_id: UUID, body: ChefTadimBilgiIn):
    """Tadım'ın sohbetten çıkardığı tercih. Rıza yoksa sessizce yazılmaz (204)."""
    await ch.bilgi_ekle(get_pool(), user_id, body.tur, body.metin, "tadim")
    return Response(status_code=204)


@ic.post("/chef-sohbet/{sohbet_id}/tur", status_code=204)
async def chef_tur_yaz(user_id: UUID, body: ChefTurIn, sohbet_id: str = ...):
    if re.match(_SOHBET_ID, sohbet_id):
        await ch.tur_kaydet(get_pool(), user_id, sohbet_id, body.soru, body.cevap, body.kartlar)
    return Response(status_code=204)


@ic.get("/chef-sohbet/{sohbet_id}", response_model=list[ChefMesajOut])
async def chef_sohbet_oku(user_id: UUID, sohbet_id: str, limit: int = Query(12, ge=1, le=50)):
    """Redis oturumu düşmüş eski sohbete dönüşte son mesajlar (oturum.yukle yedeği)."""
    rows = await ch.sohbet_mesajlari(get_pool(), user_id, sohbet_id, limit) or []
    return [ChefMesajOut(**dict(r)) for r in rows]
