"""
Admin endpoint'leri — /auth/admin/*  (#52, #53)

Ayri dosya: normal /auth/* akisi (register/login/refresh) rol farki gozetmeden calisir,
admin uclari ise HER ZAMAN require_role("admin") ister. Karistirmamak icin ayri router.

require_role zaten shared/auth_dep.py'de genel bir dependency — burada yeni bir
yetkilendirme mekanizmasi YOK, var olanin ucuncu rol degeriyle cagrilmasi var.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from shared import admin_sayilar, cache, dlq, event_bus
from shared.auth_dep import CurrentUser, require_role
from shared.internal_token import internal_headers

from services.auth.config import settings
from services.auth.db import get_pool
from services.auth.repository import admin_repo, credentials_repo
from services.auth.repository import refresh_token_repo as rt
from services.auth.schemas import BroadcastRequest, BroadcastResponse

log = logging.getLogger("auth")

router = APIRouter(prefix="/auth/admin", tags=["admin"])

# #63 — Grafana WebView'ının Android'de panel grid'ini render edememesi (faz5.md #54,
# bilinçli kapsam dışı bırakılmıştı) kullanıcı isteğiyle şimdi çözülüyor: Grafana'nın
# KENDİ dashboard'ındaki (monitoring/grafana/dashboards/lezzet-kapisi.json) AYNI PromQL
# ifadeleri burada tekrar kullanılıyor — yeni bir metrik/sorgu icat edilmedi, yalnızca
# sonucu Compose'un çizebileceği düz JSON'a indirgeniyor.
_PROM_SORGULARI = {
    "p95_gecikme": "histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[1m])) by (le, service))",
    "istek_hizi": "sum(rate(http_requests_total[1m])) by (service)",
    "kuyruk_backlog": "lk_queue_backlog",
    "kuyruk_derinlik": "lk_queue_depth",
    "exporter_calisiyor": "lk_queue_exporter_up",
}


async def _prom_sorgula(client: httpx.AsyncClient, expr: str) -> list[dict]:
    """Tek bir PromQL ifadesini çalıştırır, `result` listesini döner (hata olursa boş liste —
    bir metriğin sorgusu patlarsa panonun geri kalanı yine de gösterilsin)."""
    try:
        resp = await client.get(
            f"{settings.prometheus_url}/api/v1/query", params={"query": expr}, timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "success":
            return []
        return data["data"]["result"]
    except Exception as e:
        log.warning("prometheus sorgusu basarisiz (expr=%s): %s", expr, e)
        return []


def _by_label(result: list[dict], label: str) -> dict[str, float]:
    """[{metric:{label:x}, value:[ts, "1.23"]}, ...] -> {x: 1.23}. Etiket yoksa 'toplam' anahtarı kullanılır."""
    cikti: dict[str, float] = {}
    for satir in result:
        anahtar = satir.get("metric", {}).get(label, "toplam")
        try:
            cikti[anahtar] = float(satir["value"][1])
        except (KeyError, IndexError, ValueError):
            continue
    return cikti


@router.get("/ping")
async def ping(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    """Admin rolunun uctan uca calistigini dogrulayan minimal uc.

    Admin olmayan bir JWT ile 403 doner (require_role); token yoksa/gecersizse 401
    (get_current_user, require_role'un icinde zaten cagriliyor).
    """
    return {"status": "ok", "admin_id": admin.user_id}


@router.get("/metrics-ozet")
async def metrics_ozet(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    """#63 — Grafana'nın WebView'de render olamayan panel grid'i yerine, aynı Prometheus
    verisini düz JSON olarak döner; mobil bunu native Compose kartlarıyla çizer.

    Her sorgu BAĞIMSIZ hata yönetir (best-effort) — Prometheus'un tamamı çökmüşse boş
    sözlükler döner, admin ekranı yine açılır (yalnızca "veri yok" gösterir)."""
    async with httpx.AsyncClient() as client:
        p95, hiz, backlog, derinlik, exporter = [
            await _prom_sorgula(client, expr) for expr in _PROM_SORGULARI.values()
        ]

    exporter_ayakta = bool(exporter and float(exporter[0]["value"][1]) == 1.0)

    return {
        "p95_gecikme_ms": {k: round(v * 1000, 1) for k, v in _by_label(p95, "service").items()},
        "istek_hizi_req_sn": {k: round(v, 3) for k, v in _by_label(hiz, "service").items()},
        "kuyruk_backlog": {k: int(v) for k, v in _by_label(backlog, "stream").items()},
        "kuyruk_derinlik": {k: int(v) for k, v in _by_label(derinlik, "stream").items()},
        "exporter_calisiyor": exporter_ayakta,
    }


@router.post("/broadcast", response_model=BroadcastResponse)
async def broadcast(
    body: BroadcastRequest,
    admin: CurrentUser = Depends(require_role("admin")),
) -> BroadcastResponse:
    """#53 — tum/user/business hedefli bildirim yayini.

    Desen businesses.py'deki kampanya yayiniyla BIREBIR ayni (for alici in ...:
    event_bus.publish(STREAM_PUSH, ...)) — yeni bir mekanizma degil, var olanin
    auth_db.credentials'tan role'e gore filtrelenmis bir liste ile tekrar kullanilmasi.
    Yeni servis YOK (RAKIP_ANALIZI.md §5 "Notification Service gereksiz" karari).
    """
    pool = get_pool()
    alicilar = await credentials_repo.list_ids_by_role(pool, body.hedef)

    gonderildi = 0
    for alici in alicilar:
        try:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_ADMIN_DUYURU,
                    "recipient_id": str(alici),
                    "title": body.baslik,
                    "body": body.metin,
                },
            )
            gonderildi += 1
        except Exception as e:
            # best-effort: bir alicinin event'i basarisiz olsa da digerleri devam eder
            log.warning("admin duyurusu yayinlanamadi: alici=%s hata=%s", alici, e)

    log.info(
        "Admin duyurusu: hedef=%s alici=%d yayinlanan=%d",
        body.hedef, len(alicilar), gonderildi,
    )
    await event_bus.denetim_kaydi(admin.user_id, "duyuru", "hedef_grup", body.hedef,
                                  {"baslik": body.baslik, "alici": gonderildi})
    return BroadcastResponse(alici_sayisi=gonderildi)


# ---------------------------------------------------------------------------
# Faz 9 — denetim kaydı (kim, neyi, ne zaman karara bağladı)
# ---------------------------------------------------------------------------
@router.get("/denetim")
async def denetim(
    limit: int = Query(50, ge=1, le=200),
    hedef_id: str | None = Query(None, max_length=100),
    admin: CurrentUser = Depends(require_role("admin")),
) -> list[dict]:
    rows = await admin_repo.denetim_listele(get_pool(), limit, hedef_id)
    return [
        {
            "kayit_id": str(r["kayit_id"]),
            "admin_id": str(r["admin_id"]),
            "admin_email": r["admin_email"],
            "islem": r["islem"],
            "hedef_tur": r["hedef_tur"],
            "hedef_id": r["hedef_id"],
            "ayrinti": json.loads(r["ayrinti"]) if isinstance(r["ayrinti"], str) else r["ayrinti"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Faz 9 — kullanıcı yönetimi + askıya alma
#
# auth toplayıcıdır: kimlik/askı auth_db'de, ad/sayılar sahibi servisten iç HTTP ile gelir
# (cross-DB JOIN yok). İç çağrılar BEST-EFFORT: bir servis düşükse o alan None döner,
# ekran yine açılır.
# ---------------------------------------------------------------------------
async def _ic_get(client: httpx.AsyncClient, url: str, params: dict | None = None):
    try:
        # 25 sn: Render ücretsiz planında uyuyan servis ilk istekte ~23 sn'de uyanır; 5 sn'de
        # admin ekranı ilk açılışta her satırı "veri yok" gösteriyordu (canlı testte görüldü).
        r = await client.get(url, params=params, headers=internal_headers(), timeout=25)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning("admin iç çağrısı başarısız (%s): %s", url, e)
        return None


async def _bos_liste() -> list:
    return []


def _askida(r) -> bool:
    return r["askiya_bitis"] is not None and r["askiya_bitis"] > datetime.now(timezone.utc)


def _kimlik_ozeti(r, ad: str | None = None, foto: str | None = None) -> dict:
    askida = _askida(r)
    return {
        "id": str(r["id"]),
        "email": r["email"],
        "rol": r["role"],
        "ad": ad,
        "foto": foto,
        "dogrulandi": r["email_verified"],
        "kayit_tarihi": r["created_at"].isoformat(),
        "askida": askida,
        "askiya_bitis": r["askiya_bitis"].isoformat() if askida else None,
        "kalici": askida and r["askiya_bitis"].year >= 9999,
        "askiya_sebebi": r["askiya_sebebi"] if askida else None,
    }


async def _adlari_topla(client: httpx.AsyncClient, rows) -> dict[str, tuple[str, str | None]]:
    """id → (görünen ad, foto). Kullanıcı adı user servisinden, işletme adı business'tan."""
    kullanicilar = [str(r["id"]) for r in rows if r["role"] == "user"]
    isletmeler = [str(r["id"]) for r in rows if r["role"] == "business"]
    u, b = await asyncio.gather(
        _ic_get(client, f"{settings.user_service_url}/user-api/internal/users/batch",
                {"ids": ",".join(kullanicilar)}) if kullanicilar else _bos_liste(),
        _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/adlar",
                {"ids": ",".join(isletmeler)}) if isletmeler else _bos_liste(),
    )
    adlar = {x["user_id"]: (x["username"], x.get("profile_photo")) for x in (u or [])}
    adlar.update({x["id"]: (x["ad"], None) for x in (b or [])})
    return adlar


def _satir_sayilari(kimlik: str, rol: str, b: dict | None, m: dict | None, s: dict | None) -> dict:
    """Liste satırı: "12 yorum · 0 şikâyet" (işletmede "86 yorum aldı"). Servis düşükse None."""
    bo, mo, so = (b or {}).get(kimlik), (m or {}).get(kimlik), (s or {}).get(kimlik)
    if rol == "business":
        yorum = bo["isletme_aldigi_yorum"] if bo else None
    else:
        yorum = bo["yorum"] + mo["yemek_yorumu"] if bo and mo else None
    sikayet = (bo["sikayet_toplam"] + mo["sikayet_toplam"] + so["sikayet_toplam"]
               if bo and mo and so else None)
    return {"yorum": yorum, "sikayet": sikayet}


async def _sikayetli_kimlikler(client: httpx.AsyncClient) -> set[str] | None:
    """Son 30 günde içeriği şikâyet edilen hesaplar (üç servisin sinyali). Biri düşükse None."""
    p = {"sikayet_gun": 30}
    b, m, s = await asyncio.gather(
        _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/sinyaller",
                {**p, "yildiz_esik": 10**6}),                 # yıldız kuralı burada gereksiz
        _ic_get(client, f"{settings.menu_service_url}/menu-api/internal/admin/sinyaller", p),
        _ic_get(client, f"{settings.message_service_url}/message-api/internal/admin/sinyaller", p),
    )
    if None in (b, m, s):
        return None
    return {x["sender_id"] for v in (b, m, s) for x in v["sikayet"]}


@router.get("/kullanicilar")
async def kullanicilar(
    q: str | None = Query(None, min_length=2, max_length=60),
    filtre: str = Query("tumu", pattern="^(tumu|askida|sikayetli|isletme)$"),
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    """Arama + filtre. q yoksa en yeni hesaplar. Kaynaklar: e-posta öneki (auth_db) + kullanıcı
    adı (user) + işletme adı (business). Her satıra yorum/şikâyet sayıları toplu iç çağrıyla eklenir.

    Başlık sayıları (toplam/askıda/şikâyetli) listeden bağımsızdır: filtre çiplerinde gösterilir.
    """
    pool = get_pool()
    async with httpx.AsyncClient() as client:
        sikayetliler = await _sikayetli_kimlikler(client)
        if q:
            email_rows, u_bulunan, b_bulunan = await asyncio.gather(
                admin_repo.email_ile_ara(pool, q),
                _ic_get(client, f"{settings.user_service_url}/user-api/internal/admin/ara", {"q": q}),
                _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/ara", {"q": q}),
            )
            ek_kimlik = {x["id"] for x in (u_bulunan or []) + (b_bulunan or [])}
            ek_kimlik -= {str(r["id"]) for r in email_rows}
            rows = list(email_rows) + list(
                await admin_repo.kimlikleri_getir(pool, [UUID(k) for k in ek_kimlik]))
        elif filtre == "sikayetli":
            rows = list(await admin_repo.kimlikleri_getir(
                pool, [UUID(k) for k in list(sikayetliler or [])[:200]]))
        else:
            rows = list(await admin_repo.son_hesaplar(pool, filtre))

        # admin hesapları listede görünmez (yönetilemez)
        rows = [r for r in rows if r["role"] != "admin"]
        if filtre == "askida":
            rows = [r for r in rows if _askida(r)]
        elif filtre == "isletme":
            rows = [r for r in rows if r["role"] == "business"]
        elif filtre == "sikayetli":
            rows = [r for r in rows if sikayetliler is not None and str(r["id"]) in sikayetliler]
        rows = rows[:30]

        ids = {"ids": ",".join(str(r["id"]) for r in rows)}
        adlar, b, m, s = await asyncio.gather(
            _adlari_topla(client, rows),
            _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/kullanicilar/ozet", ids)
            if rows else _bos_sozluk(),
            _ic_get(client, f"{settings.menu_service_url}/menu-api/internal/admin/kullanicilar/ozet", ids)
            if rows else _bos_sozluk(),
            _ic_get(client, f"{settings.message_service_url}/message-api/internal/admin/kullanicilar/ozet", ids)
            if rows else _bos_sozluk(),
        )
    sayim = await admin_repo.hesap_sayilari(pool)
    hesaplar = []
    for r in rows:
        k = str(r["id"])
        satir = _kimlik_ozeti(r, *adlar.get(k, (None, None)))
        satir.update(_satir_sayilari(k, r["role"], b, m, s))
        satir["sikayetli"] = sikayetliler is not None and k in sikayetliler
        hesaplar.append(satir)
    return {
        "toplam": sayim["toplam"],
        "askida": sayim["askida"],
        "sikayetli": len(sikayetliler) if sikayetliler is not None else None,
        "hesaplar": hesaplar,
    }


async def _bos_sozluk() -> dict:
    return {}


@router.get("/kullanicilar/{kimlik}")
async def kullanici_detay(
    kimlik: UUID,
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    pool = get_pool()
    r = await admin_repo.kimlik_getir(pool, kimlik)
    if r is None or r["role"] == "admin":
        raise HTTPException(status_code=404, detail="Hesap bulunamadı.")
    async with httpx.AsyncClient() as client:
        adlar, business, menu, message, gecmis, (uyarilar_, _) = await asyncio.gather(
            _adlari_topla(client, [r]),
            _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/kullanici/{kimlik}/ozet"),
            _ic_get(client, f"{settings.menu_service_url}/menu-api/internal/admin/kullanici/{kimlik}/ozet"),
            _ic_get(client, f"{settings.message_service_url}/message-api/internal/admin/kullanici/{kimlik}/ozet"),
            admin_repo.denetim_listele(pool, 10, str(kimlik)),
            _uyarilari_hesapla(pool, client),
        )
    ozet = _kimlik_ozeti(r, *adlar.get(str(kimlik), (None, None)))
    # Servis düşükse o alan None → mobil "veri yok" gösterir (0 ile karıştırılmasın).
    hepsi = None not in (business, menu, message)
    ozet["sayilar"] = {
        "yorum": business["yorum"] if business else None,
        "yildiz": business["yildiz"] if business else None,
        "yemek_yorumu": menu["yemek_yorumu"] if menu else None,
        "mesaj": message["mesaj"] if message else None,
        "sikayet_toplam": (business["sikayet_toplam"] + menu["sikayet_toplam"]
                           + message["sikayet_toplam"]) if hepsi else None,
        "sikayet_30g": (business["sikayet_30g"] + menu["sikayet_30g"]
                        + message["sikayet_30g"]) if hepsi else None,
        "isletme_aldigi_yorum": business["isletme_aldigi_yorum"]
        if business and r["role"] == "business" else None,
        # Bu hesabı hedefleyen ya da kanıtında geçen açık uyarılar
        "uyari": sum(1 for u in uyarilar_
                     if u["hedef_id"] == str(kimlik)
                     or str(kimlik) in (u["kanit"].get("hesaplar") or [])),
    }
    ozet["gecmis"] = [
        {"islem": g["islem"], "admin_email": g["admin_email"],
         "ayrinti": json.loads(g["ayrinti"]) if isinstance(g["ayrinti"], str) else g["ayrinti"],
         "created_at": g["created_at"].isoformat()}
        for g in gecmis
    ]
    return ozet


class AskiyaAlIstegi(BaseModel):
    # None → kalıcı. Üst sınır 365 gün; daha uzunu için "kalıcı" seçilir.
    sure_gun: int | None = Field(None, ge=1, le=365)
    sebep: str = Field(..., min_length=3, max_length=300)


@router.post("/kullanicilar/{kimlik}/askiya-al")
async def askiya_al(
    kimlik: UUID,
    body: AskiyaAlIstegi,
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    """Üç katman, üçü de gerekli:
    1. auth_db kolonları → login/refresh reddedilir (kalıcı gerçek).
    2. Refresh token'lar silinir → açık oturum yenilenemez.
    3. Kuyruk Redis'te `askida:{id}` → elde kalan access token (≤15 dk) da HER serviste
       anında 403 alır (shared/auth_dep). Redis düşükse 1 ve 2 yine en geç 15 dk'da keser."""
    bitis = (datetime.now(timezone.utc) + timedelta(days=body.sure_gun)) if body.sure_gun else None
    sebep = body.sebep.strip()
    pool = get_pool()
    async with pool.acquire() as conn, conn.transaction():
        r = await admin_repo.askiya_al(conn, kimlik, bitis, sebep)
        if r is None:
            # ya hesap yok ya da admin (admin admin'i askıya alamaz) — ayırt edilmez
            raise HTTPException(status_code=404, detail="Askıya alınabilecek hesap bulunamadı.")
        await rt.delete_all_for_subject(conn, kimlik)
    try:
        await event_bus.aski_isaretle(str(kimlik), body.sure_gun * 86400 if body.sure_gun else None)
    except Exception as e:
        log.warning("askı bayrağı Redis'e yazılamadı (en geç 15 dk'da yine etkili): %s", e)
    await event_bus.denetim_kaydi(admin.user_id, "askiya_alma", "hesap", str(kimlik),
                                  {"sure_gun": body.sure_gun, "sebep": sebep})
    return {"id": str(kimlik), "askiya_bitis": r["askiya_bitis"].isoformat(),
            "kalici": body.sure_gun is None}


@router.post("/kullanicilar/{kimlik}/geri-ac")
async def geri_ac(
    kimlik: UUID,
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    # Önce Redis bayrağı: silinemezse DB'ye dokunmadan 503 → admin tekrar deneyebilir.
    # (Ters sırada kolon NULL olur, tekrar denemede 404 alınır, bayrak TTL'e kadar kalırdı.)
    try:
        await event_bus.aski_kaldir(str(kimlik))
    except Exception as e:
        log.error("askı bayrağı Redis'ten silinemedi: %s", e)
        raise HTTPException(status_code=503, detail="Askı şu an kaldırılamadı; tekrar deneyin.")
    if not await admin_repo.askiyi_kaldir(get_pool(), kimlik):
        raise HTTPException(status_code=404, detail="Askıda bir hesap bulunamadı.")
    await event_bus.denetim_kaydi(admin.user_id, "askiyi_kaldirma", "hesap", str(kimlik))
    return {"id": str(kimlik), "askida": False}


# ---------------------------------------------------------------------------
# Faz 9 · F3 — canlıda çalışan istatistik paneli
#
# Render'da Prometheus yok → /metrics-ozet orada boş. Bu pano doğrudan veritabanı
# sayılarına dayanır: her servis kendi DB'sinde sayar, auth paralel toplar.
# Servis düşükse o bölüm None ("veri yok"), diğerleri yine gelir. Cache Redis 5 dk.
# ---------------------------------------------------------------------------
_ISTATISTIK_TTL = 300


@router.get("/istatistik")
async def istatistik(
    gun: int = Query(7, ge=1, le=90),
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    anahtar = f"admin:istatistik:{gun}"
    onbellek = await cache.get_json(anahtar)
    if onbellek is not None:
        return onbellek

    pool = get_pool()
    p = {"gun": gun}
    async with httpx.AsyncClient() as client:
        kimlik, user, business, menu, message = await asyncio.gather(
            _auth_sayilari(pool, gun),
            _ic_get(client, f"{settings.user_service_url}/user-api/internal/admin/sayilar", p),
            _ic_get(client, f"{settings.business_service_url}/business-api/internal/admin/sayilar", p),
            _ic_get(client, f"{settings.menu_service_url}/menu-api/internal/admin/sayilar", p),
            _ic_get(client, f"{settings.message_service_url}/message-api/internal/admin/sayilar", p),
        )
    sonuc = {
        "gun": gun,
        "olusturma": datetime.now(timezone.utc).isoformat(),
        "hesap": kimlik,
        "profil": user,
        "isletme": business,
        "menu": menu,
        "mesaj": message,
    }
    # Eksik bölüm varken cache'leme: servis ayağa kalkınca 5 dk "veri yok" görülmesin.
    if None not in (user, business, menu, message):
        await cache.set_json(anahtar, sonuc, _ISTATISTIK_TTL)
    return sonuc


async def _auth_sayilari(pool, gun: int) -> dict:
    return {
        "kayit": await admin_sayilar.metrik(pool, "credentials", gun, "role <> 'admin'"),
        "dogrulanmis": await admin_sayilar.say(
            pool, "SELECT count(*) FROM credentials WHERE email_verified AND role <> 'admin'"),
        "kullanici": await admin_sayilar.say(pool, "SELECT count(*) FROM credentials WHERE role = 'user'"),
        "isletme": await admin_sayilar.say(pool, "SELECT count(*) FROM credentials WHERE role = 'business'"),
        "askida": await admin_sayilar.say(
            pool, "SELECT count(*) FROM credentials WHERE askiya_bitis > now()"),
    }


# ---------------------------------------------------------------------------
# Faz 9 · F4 — şüpheli etkinlik uyarıları
#
# Anlık hesaplanır (uyarı tablosu yok, cronjob yok): servisler ham sinyali verir, kural
# kararı burada. Saklanan tek şey admin'in kararı (admin_uyari_karar). Anahtar, olayın
# BÜYÜMESİNİ içerir (şikâyet sayısı, hesap sayısı): "yok say" denmiş bir grup yeni bir
# hesap/şikâyet alırsa yeni anahtarla yeniden görünür.
# ---------------------------------------------------------------------------
async def _uyarilari_hesapla(pool, client: httpx.AsyncClient) -> tuple[list[dict], list[str]]:
    s = settings
    p = {"sikayet_gun": s.uyari_sikayet_gun}
    business, menu, message, ip_gruplari = await asyncio.gather(
        _ic_get(client, f"{s.business_service_url}/business-api/internal/admin/sinyaller",
                {**p, "yildiz_esik": s.uyari_yildiz_esik, "yildiz_kat": s.uyari_yildiz_kat}),
        _ic_get(client, f"{s.menu_service_url}/menu-api/internal/admin/sinyaller", p),
        _ic_get(client, f"{s.message_service_url}/message-api/internal/admin/sinyaller", p),
        admin_repo.ayni_ip_kayitlar(pool, s.uyari_ip_esik),
    )
    eksik = [ad for ad, v in (("business", business), ("menu", menu), ("message", message)) if v is None]
    bugun = datetime.now(timezone.utc).date().isoformat()
    uyarilar: list[dict] = []

    # 1) Yıldız bombardımanı
    for b in (business or {}).get("yildiz_bombardimani", []):
        uyarilar.append({
            "anahtar": f"yildiz:{b['business_id']}:{bugun}", "tur": "yildiz_bombardimani",
            "onem": "yuksek", "baslik": "Yıldız bombardımanı",
            "ozet": f"{b['ad']} · 24 saatte {b['dusuk_24s']} adet ≤1 yıldız "
                    f"(normalde günde {b['gunluk_ort']:g})",
            "hedef_tur": "isletme", "hedef_id": b["business_id"], "kanit": b,
        })

    # 2) Çok şikâyet alan kişi (üç servisin toplamı)
    toplam: dict[str, dict[str, int]] = {}
    for kaynak, veri in (("yorum", business), ("yemek_yorumu", menu), ("mesaj", message)):
        for x in (veri or {}).get("sikayet", []):
            toplam.setdefault(x["sender_id"], {})[kaynak] = x["sayi"]
    sikayetliler = {k: v for k, v in toplam.items() if sum(v.values()) >= s.uyari_sikayet_esik}
    kimlik_satirlari = await admin_repo.kimlikleri_getir(pool, [UUID(k) for k in sikayetliler])
    adlar = await _adlari_topla(client, kimlik_satirlari)
    for kimlik, dagilim in sikayetliler.items():
        n = sum(dagilim.values())
        ad = adlar.get(kimlik, (None, None))[0] or kimlik[:8]
        uyarilar.append({
            "anahtar": f"sikayet:{kimlik}:{n}", "tur": "cok_sikayet",
            "onem": "yuksek" if n >= 2 * s.uyari_sikayet_esik else "orta",
            "baslik": "Çok şikâyet alan kullanıcı",
            "ozet": f"{ad} · {s.uyari_sikayet_gun} günde {n} şikâyet",
            "hedef_tur": "hesap", "hedef_id": kimlik, "kanit": dagilim,
        })

    # 3) Aynı IP özetinden çok hesap
    for g in ip_gruplari:
        n = len(g["kimlikler"])
        uyarilar.append({
            "anahtar": f"ip:{g['kayit_ip_hash'][:16]}:{n}", "tur": "ayni_ip",
            "onem": "orta", "baslik": "Aynı IP'den çok hesap",
            "ozet": f"Tek adresten 24 saatte {n} kayıt · " + ", ".join(g["epostalar"][:3]),
            "hedef_tur": "hesap", "hedef_id": str(g["kimlikler"][0]),
            "kanit": {"hesaplar": [str(k) for k in g["kimlikler"]]},
        })

    # 4) Açık çekilişte aynı IP grubundan birden çok katılımcı
    cekilisler = (business or {}).get("cekilis", [])
    tum_katilimci = {u for c in cekilisler for u in c["katilimcilar"]}
    ozetler = await admin_repo.ip_ozetleri(pool, [UUID(u) for u in tum_katilimci])
    for c in cekilisler:
        gruplar: dict[str, list[str]] = {}
        for u in c["katilimcilar"]:
            if u in ozetler:
                gruplar.setdefault(ozetler[u], []).append(u)
        for ozet, uyeler in gruplar.items():
            if len(uyeler) >= 2:
                uyarilar.append({
                    "anahtar": f"cekilis:{c['cekilis_id']}:{ozet[:16]}:{len(uyeler)}",
                    "tur": "cekiliste_ayni_ip", "onem": "yuksek",
                    "baslik": "Çekilişte aynı ağ",
                    "ozet": f"{c['isletme']} · '{c['odul']}' çekilişinde tek adresten "
                            f"{len(uyeler)} katılımcı",
                    "hedef_tur": "cekilis", "hedef_id": c["cekilis_id"],
                    "kanit": {"hesaplar": uyeler},
                })

    kararli = await admin_repo.kararli_uyarilar(pool)
    uyarilar = [u for u in uyarilar if u["anahtar"] not in kararli]
    uyarilar.sort(key=lambda u: u["onem"] != "yuksek")          # yüksek önce
    return uyarilar, eksik


@router.get("/uyarilar")
async def uyarilar(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    async with httpx.AsyncClient() as client:
        liste, eksik = await _uyarilari_hesapla(get_pool(), client)
    # `eksik`: yanıt vermeyen servisler — mobil "bazı kurallar denetlenemedi" gösterir
    return {"uyarilar": liste, "eksik_servisler": eksik}


class UyariKarari(BaseModel):
    karar: str = Field(..., pattern="^(incelendi|yok_say)$")


@router.post("/uyarilar/{anahtar}/karar", status_code=204)
async def uyari_karar(
    anahtar: str,
    body: UyariKarari,
    admin: CurrentUser = Depends(require_role("admin")),
) -> None:
    if len(anahtar) > 200 or ":" not in anahtar:
        raise HTTPException(status_code=422, detail="Geçersiz uyarı anahtarı.")
    await admin_repo.uyari_karar_ver(get_pool(), anahtar, body.karar, UUID(admin.user_id))
    await event_bus.denetim_kaydi(admin.user_id, f"uyari_{body.karar}", "uyari", anahtar)


# ---------------------------------------------------------------------------
# Faz 9 · F5 — sistem sağlığı + DLQ
#
# Sağlık: her servisin /ready'si (DB'ye ping atar) + yanıt süresi. Render ücretsiz
# planında uyuyan servis ilk istekte ~23-30 sn uyanır; zaman aşımı 25 sn → "uykuda",
# bu bir arıza değil uyku olabilir (mobil bunu amber gösterir).
# Kuyruk: shared/dlq.py (scripts/dlq.py ile aynı kaynak).
# ---------------------------------------------------------------------------
async def _saglik(client: httpx.AsyncClient, ad: str, temel: str) -> dict:
    baslangic = time.perf_counter()
    try:
        r = await client.get(f"{temel}/ready", timeout=25)     # uyanma payı (_ic_get ile aynı)
        durum = "ayakta" if r.status_code == 200 else "hazir_degil"
    except httpx.TimeoutException:
        durum = "uykuda"            # Render ücretsiz plan: ilk istekte ~30 sn uyanır
    except Exception:
        durum = "yanit_yok"
    return {"servis": ad, "durum": durum,
            "sure_ms": round((time.perf_counter() - baslangic) * 1000)}


@router.get("/sistem")
async def sistem(admin: CurrentUser = Depends(require_role("admin"))) -> dict:
    s = settings
    hedefler = [("user", s.user_service_url), ("business", s.business_service_url),
                ("menu", s.menu_service_url), ("message", s.message_service_url),
                ("media", s.media_service_url), ("chatbot", s.chatbot_service_url)]
    async with httpx.AsyncClient() as client:
        servisler = await asyncio.gather(*(_saglik(client, ad, url) for ad, url in hedefler))
    # auth kendini HTTP ile sormaz: bu yanıtı üreten zaten o; DB ping'i yeter.
    try:
        await get_pool().fetchval("SELECT 1")
        auth_durum = "ayakta"
    except Exception:
        auth_durum = "hazir_degil"
    try:
        kuyruklar = await dlq.ozet(event_bus.get_queue())
    except Exception as e:
        log.warning("kuyruk özeti alınamadı: %s", e)
        kuyruklar = None                               # mobil: "kuyruk Redis'ine ulaşılamadı"
    return {
        "servisler": [{"servis": "auth", "durum": auth_durum, "sure_ms": 0}, *servisler],
        "kuyruklar": kuyruklar,
    }


def _stream_dogrula(stream: str) -> str:
    try:
        return dlq.gecerli_stream(stream)
    except ValueError:
        raise HTTPException(status_code=404, detail="Bilinmeyen kuyruk.")


@router.get("/dlq/{stream}")
async def dlq_listele(
    stream: str,
    adet: int = Query(20, ge=1, le=100),
    admin: CurrentUser = Depends(require_role("admin")),
) -> list[dict]:
    return await dlq.listele(event_bus.get_queue(), _stream_dogrula(stream), adet)


@router.post("/dlq/{stream}/yeniden-dene")
async def dlq_yeniden_dene(
    stream: str,
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    sonuc = await dlq.yeniden_dene(event_bus.get_queue(), _stream_dogrula(stream))
    await event_bus.denetim_kaydi(admin.user_id, "dlq_yeniden_dene", "kuyruk", stream, sonuc)
    return sonuc


@router.post("/dlq/{stream}/temizle")
async def dlq_temizle(
    stream: str,
    admin: CurrentUser = Depends(require_role("admin")),
) -> dict:
    silinen = await dlq.temizle(event_bus.get_queue(), _stream_dogrula(stream))
    await event_bus.denetim_kaydi(admin.user_id, "dlq_temizle", "kuyruk", stream, {"silinen": silinen})
    return {"silinen": silinen}
