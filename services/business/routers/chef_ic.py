"""
Chef v2 eylemleri için İÇ UÇLAR (hafiza/chef-v2.md §22) — yalnız chatbot çağırır.

Chef YAZMAZ: rezervasyon oluşturma/iptal ve çekilişe katılma, kullanıcının kartta onayıyla
MOBİLDEN kullanıcının kendi JWT'siyle mevcut uçlara gider. Buradaki uçlar salt okunurdur ve
Chef'in "taslak/özet" kartlarını doldurur.

Kimlik (user_id) yolda gelir ama MODEL üretmez: chatbot onu JWT'den okuyup koyar
(services/chatbot/kimlik.py). Uçlar internal token ister; gateway /internal/ yollarını dışarıya
kapatır.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from shared.internal_auth import require_internal_token

from services.business.db import get_pool
from services.business.repository import campaigns_repo, cekilis_repo
from services.business.repository import rezervasyon_repo as rr
from services.business.schemas import CampaignOut, CekilisNearbyOut, KatildigimCekilisOut, KuponOut, RezOut

router = APIRouter(
    prefix="/business-api/internal",
    tags=["chef-ic"],
    dependencies=[Depends(require_internal_token)],
)


@router.get("/users/{user_id}/rezervasyonlar", response_model=list[RezOut])
async def kullanici_rezervasyonlari(user_id: UUID):
    """Kullanıcının rezervasyonları (yeniden eskiye) — Chef "rezervasyonumu iptal et / değiştir"."""
    return [RezOut(**r) for r in await rr.kullanici_listesi(get_pool(), user_id)]


@router.get("/users/{user_id}/cekilis-ozeti")
async def kullanici_cekilis_ozeti(user_id: UUID, limit: int = Query(10, ge=1, le=30)):
    """Kullanıcının katıldığı çekilişler + kazandığı kuponlar — Chef "çekiliş sonucu"."""
    pool = get_pool()
    katildiklari = [KatildigimCekilisOut(**dict(r)).model_dump(mode="json")
                    for r in await cekilis_repo.my_participations(pool, user_id, limit, 0)]
    kuponlar = [KuponOut(**dict(r)).model_dump(mode="json") for r in await cekilis_repo.my_coupons(pool, user_id)]
    return {"katildiklari": katildiklari, "kuponlar": kuponlar}


@router.get("/firsatlar/yakinimda")
async def yakin_firsatlar(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_m: int = Query(5_000, ge=100, le=50_000),
    limit: int = Query(5, ge=1, le=20),
):
    """Yakındaki kampanya + çekiliş tek listede (Figma 08 "Fırsatlar" kartı)."""
    pool = get_pool()
    kampanyalar = [CampaignOut(**dict(r)).model_dump(mode="json")
                   for r in await campaigns_repo.nearby(pool, lat, lng, radius_m, limit)]
    cekilisler = [CekilisNearbyOut(**{**dict(r), "katildim": False}).model_dump(mode="json")
                  for r in await cekilis_repo.nearby(pool, lat, lng, radius_m, limit)]
    return {"kampanyalar": kampanyalar, "cekilisler": cekilisler}


# ---------------------------------------------------------------------------
# İşletme Chef'i (Faz 13.6 · chef-v2.md §25) — Figma 22 haftalık özet · 23 puan düşüşü ·
# 25 rakipler · #28 haftalık aksiyon kartı. Hepsi mevcut veriden türetilir, YENİ TABLO YOK.
# ---------------------------------------------------------------------------
from services.business.repository import businesses_repo as br  # noqa: E402

_SIKAYET = {0: "hijyen", 1: "kurye", 2: "lezzet", 3: "porsiyon", 4: "eksik ürün", 5: "fiyat"}


def aksiyonlar(ozet: dict) -> list[dict]:
    """#28 — veriden "ne yapmalı" çıkaran KURALLAR (LLM değil: işletmeye uydurma tavsiye verilmez).
    Her öneri bir gerekçe sayısı taşır; en fazla 3 tane, önem sırasıyla."""
    oneriler = []
    if ozet["cevapsiz_yorum"] >= 3:
        oneriler.append({"oncelik": 1, "baslik": f"{ozet['cevapsiz_yorum']} yoruma cevap ver",
                         "gerekce": "Cevaplanan yorumlar sonraki ziyaretçilerin güvenini artırır."})
    if ozet.get("artan_sikayet"):
        a = ozet["artan_sikayet"]
        oneriler.append({"oncelik": 1, "baslik": f"'{a['etiket']}' şikâyetlerine bak",
                         "gerekce": f"Son hafta {a['bu']} yorum, önceki haftaların ortalaması {a['onceki']}."})
    d = ozet["hafta"]
    if d["bu_ort"] is not None and d["gecen_ort"] is not None and d["bu_ort"] + 0.3 <= d["gecen_ort"]:
        oneriler.append({"oncelik": 2, "baslik": "Puan bu hafta düştü",
                         "gerekce": f"{d['gecen_ort']:.1f} → {d['bu_ort']:.1f} ({d['bu_oy']} oy)."})
    rakip = [r for r in ozet["rakipler"] if r.get("average_star")]
    if rakip and ozet["average_star"] and ozet["average_star"] + 0.3 < max(r["average_star"] for r in rakip):
        en = max(rakip, key=lambda r: r["average_star"])
        oneriler.append({"oncelik": 3, "baslik": f"1 km içinde {en['business_name']} önde",
                         "gerekce": f"Onların puanı {en['average_star']:.1f}, seninki {ozet['average_star']:.1f}."})
    if d["bu_yorum"] == 0 and d["gecen_yorum"] == 0:
        oneriler.append({"oncelik": 3, "baslik": "Görünürlüğü artır: bir kampanya yayınla",
                         "gerekce": "İki haftadır yeni yorum yok."})
    return sorted(oneriler, key=lambda o: o["oncelik"])[:3]


@router.get("/businesses/{business_id}/chef-ozet")
async def isletme_chef_ozet(business_id: UUID):
    pool = get_pool()
    isletme = await br.get_business_by_id(pool, business_id)
    if isletme is None:
        return {"bulunamadi": True}
    s = (await br.stats_for(pool, [business_id])).get(str(business_id)) or {}
    hafta = dict(await br.iki_hafta(pool, business_id))
    for k in ("bu_ort", "gecen_ort"):
        hafta[k] = float(hafta[k]) if hafta[k] is not None else None
    trend = [dict(r) for r in await br.label_trend(pool, business_id, 4)]
    # En çok ARTAN şikâyet etiketi: son hafta vs önceki haftaların ortalaması.
    artan = None
    if len(trend) >= 2:
        son, onceki = trend[-1], trend[:-1]
        adaylar = []
        for i, ad in _SIKAYET.items():
            kolon = br.LABEL_ADLARI[i]
            ort = sum(t[kolon] for t in onceki) / len(onceki)
            if son[kolon] >= 2 and son[kolon] >= 2 * max(ort, 0.5):
                adaylar.append((son[kolon] - ort, i, ad, son[kolon], round(ort, 1)))
        if adaylar:
            _, i, ad, bu, ort = max(adaylar)
            ornek = await br.ornek_sikayet(pool, business_id, i)
            artan = {"etiket": ad, "bu": bu, "onceki": ort, "ornek": ornek["comment"] if ornek else None}
    rakipler = []
    if isletme["latitude"] is not None:
        yakin = await br.list_nearby(pool, isletme["latitude"], isletme["longitude"], 1000, 8)
        ids = [r["business_id"] for r in yakin if r["business_id"] != business_id][:5]
        sayac = await br.stats_for(pool, ids) if ids else {}
        for r in yakin:
            if r["business_id"] in ids:
                st = sayac.get(str(r["business_id"])) or {}
                rakipler.append({"business_id": str(r["business_id"]), "business_name": r["business_name"],
                                 "mesafe_m": round(r["mesafe_m"]), "average_star": st.get("average_star"),
                                 "count_star": st.get("count_star"), "price_level": r.get("price_level")})
    ozet = {
        "business_id": str(business_id), "business_name": isletme["business_name"],
        "average_star": s.get("average_star"), "count_star": s.get("count_star"),
        "count_comments": s.get("count_comments"), "labels": list(s.get("labels") or []),
        "cevapsiz_yorum": await br.unanswered_comments(pool, business_id),
        "hafta": hafta, "etiket_trendi": [{**t, "hafta": t["hafta"].isoformat()} for t in trend],
        "artan_sikayet": artan, "rakipler": rakipler,
    }
    ozet["aksiyonlar"] = aksiyonlar(ozet)
    return ozet
