"""
İşletme uçları — /business-api/businesses

  POST   /businesses          → kişiselleştirme (profil oluştur)   [rol: business, sub=business_id]
  GET    /businesses/me       → kendi profilim (GATE bunu sorar; 404 = kişiselleştirme yok)
  GET    /businesses?city=..  → ile göre liste
  GET    /businesses/{id}     → işletme detayı (+ count_clicks)
  PATCH  /businesses/{id}     → profil güncelle                      [yalnızca sahibi: sub==id]

Yetki iki katman: get_current_user/require_role (kimlik+rol) + uçtaki sub==owner (sahiplik).
Rota sırası önemli: /businesses/me, /businesses/{id}'DEN ÖNCE tanımlı (yoksa "me" id sanılır).
"""

import json
import logging
from datetime import datetime, timezone
from uuid import UUID

from shared.mesafe import mesafe_yazi
from fastapi import APIRouter, Depends, HTTPException, Query

from shared import cache, event_bus, odul, qr_sign
from shared.idempotency import Idem, idempotent
from shared.internal_auth import require_internal_token
from shared.kvkk import ANONIM_KULLANICI
from shared.ratelimit import rate_limit

from services.business import saatler
from services.business.config import settings
from services.business.db import get_pool
from shared.auth_dep import CurrentUser, get_current_user, require_role
from services.business import message_client
from services.business.repository import doluluk_repo
from services.business.repository import rezervasyon_repo
from services.business.repository import businesses_repo as br
from services.business.repository import social_repo as sr
from services.business.repository import campaigns_repo as c_repo
from services.business.repository import qa_repo as qa
from services.business.schemas import (
    AnswerCreate,
    AnswerOut,
    CampaignCreate,
    CampaignOut,
    CheckInCreate,
    CommentEditRequest,
    CheckInOut,
    CheckInStatusOut,
    PopularHourOut,
    SearchResultOut,
    QrOut,
    QuestionCreate,
    QuestionOut,
    VerifyConfirmIn,
    VerifyStartOut,
    ActivityPoint,
    BusinessCreate,
    BusinessNearbyOut,
    BusinessOut,
    BusinessUpdate,
    ClassifyRequest,
    CommentCreate,
    CommentOut,
    CommentVoteRequest,
    InternalCommentsOut,
    LabelTrendPoint,
    MyStarOut,
    ReplyRequest,
    ReportCreate,
    ResolveReportRequest,
    StarBucket,
    StarRequest,
    StatisticsOut,
    SummaryOut,
    YorumAnaliziOut,
)

# --- #4 — hesap bazlı hız sınırları (NGINX'in IP limitinin ÜSTÜNE ikinci katman) ---
# Sayılar "normal kullanıcıyı hiç rahatsız etmeyen, botu hemen durduran" aralıkta:
# gerçek bir kullanıcı 5 dakikada 5 yorum yazmaz; sahte yorum üreten bir script yazar.
YORUM_LIMITI = rate_limit("comment", limit=5, window_s=300)     # 5 yorum / 5 dk
OY_LIMITI = rate_limit("star", limit=30, window_s=300)          # 30 oy / 5 dk (gezinirken hızlı olabilir)
BILDIRIM_LIMITI = rate_limit("report", limit=10, window_s=3600) # 10 bildirim / saat
CHECKIN_LIMITI = rate_limit("checkin", limit=10, window_s=3600) # 10 check-in / saat (#49)
# 10/saat: dürüst kullanıcı bir saatte 10 restorana giremez; betikle toplu check-in denemesini keser.

router = APIRouter(prefix="/business-api", tags=["business"])
logger = logging.getLogger("business")

# --- Cache (yalnızca SABİT profil) + stats bindirme -------------------------
# Profil neredeyse hiç değişmez → cache'lenir, PATCH'te invalidate. Oynak sayaçlar
# (business_stats) ASLA cache'lenmez; her istekte taze bindirilir (menu deseni).
_PROFILE_TTL = 24 * 60 * 60          # emniyet supabı; asıl invalidasyon PATCH'te
_STAT_FIELDS = ("average_star", "total_star", "count_star", "count_comments", "count_clicks", "labels",
                "average_star_verified", "total_star_verified", "count_star_verified",
                "count_comments_verified")
_STAT_DEFAULT = {
    "average_star": 0.0, "total_star": 0.0, "count_star": 0, "count_comments": 0,
    "count_clicks": 0, "labels": [0] * 8,
    # #48 - dogrulanmis ikizler; stats satiri olmayan isletme burada da 0'da kalir
    "average_star_verified": 0.0, "total_star_verified": 0.0,
    "count_star_verified": 0, "count_comments_verified": 0,
}


def _profile_key(business_id: str) -> str:
    return f"business:profile:{business_id}"


def _profile_to_cache(row) -> dict:
    """SABİT profil satırı → JSON-güvenli dict (datetime→ISO, UUID→str) — cache + yanıt için."""
    d = dict(row)
    d["business_id"] = str(d["business_id"])
    if d.get("created_at") is not None:
        d["created_at"] = d["created_at"].isoformat()
    # JSONB metnini burada çözüyoruz ki cache'te de düzgün JSON dursun.
    # `open_now` BİLEREK EKLENMEZ: cache'e yazılan her şey 24 saat yaşar, "açık mı"
    # ise dakikalar içinde değişir. Hesap yanıt üretilirken yapılır (_profili_duzenle).
    oh = d.get("opening_hours")
    if isinstance(oh, str):
        d["opening_hours"] = json.loads(oh) if oh else None
    if d.get("amenities") is None:
        d["amenities"] = []
    return d


def _profili_duzenle(d: dict) -> dict:
    """#1 — profil dict'ini yanıta hazırlar: JSONB'yi çözer ve `open_now`'ı HESAPLAR.

    opening_hours: asyncpg JSONB'yi METİN olarak döndürür (özel codec kurulmadı) → dict'e çevir.
    open_now: veritabanında TUTULMAZ, cache'lenmez; her yanıtta yeniden hesaplanır.
    Sebep: profil 24 saat cache'te duruyor, "açık mı" 5 dakikada değişiyor — hesaplanmış
    değeri cache'e yazmak cache'i yalancı yapardı."""
    oh = d.get("opening_hours")
    if isinstance(oh, str):
        d["opening_hours"] = json.loads(oh) if oh else None
    if d.get("amenities") is None:
        d["amenities"] = []
    d["open_now"] = saatler.acik_mi(d.get("opening_hours"))
    return d


def _bildirim_ozeti(metin: str, uzunluk: int = 80) -> str:
    """Bildirim gövdesi için kısa özet.

    NEDEN KIRPILIYOR: bildirim gölgesinde zaten ~2 satır görünüyor; 2000 karakterlik
    bir yorumu olduğu gibi göndermek hem FCM yükünü büyütür hem de kullanıcıya
    hiçbir şey kazandırmaz. Sonunda "…" olması, devamının uygulamada olduğunu söyler.
    """
    tek_satir = " ".join(metin.split())
    return tek_satir if len(tek_satir) <= uzunluk else tek_satir[: uzunluk - 1] + "…"


def _guven_bindir(d: dict) -> dict:
    """#48 — HANGİ puanın gösterileceğine karar verir. Karar TEK YERDE, router'da.

    Neden SQL'de değil: eşik (TRUST_MIN_VERIFIED) bir ayar; SQL'e gömseydik eşiği
    değiştirmek tüm satırlar için worker'ı yeniden koşturmayı gerektirirdi.

    NEDEN EŞİK VAR: eşiksiz bir kural, 1 doğrulanmış 5 yıldızın 40 gerçek oyu gölgeleyip
    "5.0" göstermesine izin verirdi — bu, doğrulamayı güven aracı olmaktan çıkarıp YENİ
    BİR MANİPÜLASYON ARACINA çevirirdi. Eşik, kuralı ancak istatistiksel olarak anlamlı
    olduğu andan itibaren uygular.

    display_star_source, mobilin rengi seçmesi içindir:
      verified   → yeşil ✓ "38 doğrulanmış değerlendirme"
      unverified → GRİ "40 değerlendirme · henüz doğrulanmamış"  (kırmızı DEĞİL:
                   "doğrulayamadık" demek "bu yalan" demek değildir)
      none       → "Henüz değerlendirilmedi"
    """
    if d.get("count_star_verified", 0) >= settings.trust_min_verified:
        d["display_star"] = d.get("average_star_verified", 0)
        d["display_star_count"] = d.get("count_star_verified", 0)
        d["display_star_source"] = "verified"
    elif d.get("count_star", 0) > 0:
        d["display_star"] = d.get("average_star", 0)
        d["display_star_count"] = d.get("count_star", 0)
        d["display_star_source"] = "unverified"
    else:
        d["display_star"] = None
        d["display_star_count"] = 0
        d["display_star_source"] = "none"
    return d


async def _attach_stats(pool, items: list[dict]) -> list[dict]:
    """Sabit profil dict'lerine OYNAK sayaçları (business_stats) bindirir — cache'lenmez, her
    istekte taze. Stats satırı olmayan işletme varsayılan 0'larda kalır."""
    if not items:
        return items
    for it in items:
        _profili_duzenle(it)
    ids = [UUID(str(it["business_id"])) for it in items]
    smap = await br.stats_for(pool, ids)
    for it in items:
        s = smap.get(str(it["business_id"]))
        for f in _STAT_FIELDS:
            it[f] = (s[f] if s is not None else _STAT_DEFAULT[f])
        _guven_bindir(it)
    return items


# ---------------------------------------------------------------------------
# create (kişiselleştirme)
# ---------------------------------------------------------------------------
@router.post("/businesses", status_code=201, response_model=BusinessOut)
async def create_business(
    body: BusinessCreate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Profil oluşturur. business_id İSTEKTEN DEĞİL token'daki sub'dan gelir.
    Profil zaten varsa 409 (kişiselleştirme tek kez)."""
    pool = get_pool()
    alanlar = body.model_dump()
    hata = saatler.gecerli_mi(alanlar.get("opening_hours"))
    if hata:
        raise HTTPException(status_code=422, detail=hata)
    # JSONB'ye METİN olarak gider (asyncpg dict kabul etmez, özel codec kurulmadı).
    alanlar["opening_hours"] = (
        json.dumps(alanlar["opening_hours"], ensure_ascii=False)
        if alanlar.get("opening_hours") is not None else None
    )
    row = await br.create_business(pool, UUID(user.user_id), **alanlar)
    if row is None:
        raise HTTPException(status_code=409, detail="İşletme profili zaten oluşturulmuş.")

    # Kişiselleştirme tamamlandı → hoş geldin maili işini kuyruğa bırak.
    # BEST-EFFORT: kuyruk erişilemezse profil oluşturma başarısız SAYILMAZ (mail ikincil).
    # Mail Worker bu işi tüketip Auth'tan sub_id→email çözecek ve maili gönderecek (sonraki parça).
    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {"type": event_bus.EVENT_MAIL_WELCOME, "sub_id": user.user_id},
        )
    except Exception as e:
        logger.warning("Hoş geldin maili kuyruğa bırakılamadı (profil yine de oluştu): %s", e)

    return (await _attach_stats(pool, [dict(row)]))[0]   # yeni profil → stats 0'lar


# ---------------------------------------------------------------------------
# me (GATE kontrolü)  — {id}'DEN ÖNCE tanımlı olmalı
# Burayada cache atmalıyım.
# ---------------------------------------------------------------------------
@router.get("/businesses/me/vizeler")
async def ilce_vizeleri(city: str | None = Query(default=None, pattern=r"^\d{2}$"),
                        user: CurrentUser = Depends(get_current_user)):
    """#31 Gastro-pasaport "vizeler" — puan ya da yorum verdiğin işletmelerin ilçeleri.
    `/businesses/me`'den ÖNCE: sabit yol, `{business_id}` tarafından yutulmasın."""
    return await br.vizeler(get_pool(), UUID(user.user_id), city)


@router.get("/businesses/me", response_model=BusinessOut)
async def get_my_business(user: CurrentUser = Depends(get_current_user)):
    """Kendi profilim. 404 → kişiselleştirme YAPILMAMIŞ (mobil GATE bunu görüp
    kişiselleştirme ekranına atar); 200 → yapılmış (feed'e)."""
    pool = get_pool()
    row = await br.get_business_by_id(pool, UUID(user.user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="İşletme profili bulunamadı.")
    # /me bilinçli CACHE'lenMEZ (kişiye özel, ucuz PK lookup) — sadece oynak sayaçları bindir.
    return (await _attach_stats(pool, [dict(row)]))[0]


# ---------------------------------------------------------------------------
# list (ile göre)
# ---------------------------------------------------------------------------
@router.get("/businesses", response_model=list[BusinessOut])
async def list_businesses(
    city: str = Query(min_length=1, max_length=2, description="Plaka kodu, ör. 06"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Bir ildeki işletmeler (en yeni önce, sayfalı)."""
    pool = get_pool()
    rows = await br.list_by_city(pool, city, limit, offset)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# nearby (yakınımdaki — PostGIS)   — /{id}'DEN ÖNCE (çakışma yok: farklı yol)
# ---------------------------------------------------------------------------
@router.get("/nearby", response_model=list[BusinessNearbyOut])
async def nearby(
    lat: float = Query(ge=-90, le=90, description="Enlem (kullanıcının konumu)"),
    lng: float = Query(ge=-180, le=180, description="Boylam (kullanıcının konumu)"),
    radius_m: int = Query(5000, ge=1, le=200000, description="Yarıçap (metre); varsayılan 5 km, en fazla 200 km"),
    limit: int = Query(20, ge=1, le=100),
    open_now: bool = Query(False, description="#1 — yalnızca ŞU AN açık olanlar"),
    price_level: int | None = Query(None, ge=1, le=4, description="#1 — fiyat segmenti (1=₺ … 4=₺₺₺₺)"),
    sakin: bool = Query(False, description="Faz 10 — yalnız şu an sakin olanlar (doluluk < %50, kuyruk yok, veri taze)"),
    manzara: str | None = Query(None, pattern="^(deniz|orman|dag|gol|sehir|bahce)$",
                                description="Faz 10 — yalnız bu manzaraya sahip kat/bölümü olanlar"),
    rezervasyon: bool = Query(False, description="Faz 12 — yalnız rezervasyon alanlar (grup kararı 'Öner')"),
    user: CurrentUser = Depends(get_current_user),
):
    """(lat,lng) merkezinin radius_m metre içindeki işletmeler, EN YAKIN önce (mesafe_m ile).
    #1: open_now / price_level filtreleri SQL'de uygulanır (LIMIT'ten önce elenmeleri gerekir).
    Faz 10: her satıra doluluk rozeti; `sakin` filtresi rozet üzerinden uygulanır (doluluk
    verisi girmeyen işletme "sakin" sayılmaz — bilinmeyeni sakin göstermek yanıltırdı)."""
    pool = get_pool()
    genis = sakin or manzara is not None or rezervasyon   # süzülecekse önce daha çok aday al
    rows = await br.list_nearby(pool, lat, lng, radius_m, 100 if genis else limit,
                                open_now=open_now, price_level=price_level)
    liste = await _attach_stats(pool, [dict(r) for r in rows])   # mesafe_m korunur, stats bindirilir
    idler = [r["business_id"] for r in liste]
    rozet = await doluluk_repo.rozetler(pool, idler)
    manz = await doluluk_repo.manzaralar(pool, idler)
    for r in liste:
        k = str(r["business_id"])
        if k in rozet or k in manz:
            r["doluluk"] = {**rozet.get(k, {}), "manzaralar": manz.get(k, [])}
    if manzara:
        liste = [r for r in liste if r.get("doluluk") and manzara in r["doluluk"]["manzaralar"]]
    if sakin:
        liste = [r for r in liste if r.get("doluluk") and r["doluluk"].get("oran") is not None
                 and not r["doluluk"]["eski_mi"] and r["doluluk"]["oran"] < 0.5
                 and r["doluluk"]["kuyruk"] == 0]
    if rezervasyon:
        acik = await rezervasyon_repo.aktif_olanlar(pool, [r["business_id"] for r in liste])
        liste = [r for r in liste if str(r["business_id"]) in acik]
    return liste[:limit]


# ---------------------------------------------------------------------------
# search (isimle arama)   — /businesses/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
@router.get("/businesses/search", response_model=list[BusinessOut])
async def search_businesses(
    q: str = Query(min_length=1, max_length=120, description="İşletme adı (içeren, harf duyarsız)"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    sort: str = Query("name", pattern="^(name|rating|comments)$", description="Sıralama"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    open_now: bool = Query(False, description="#1 — yalnızca ŞU AN açık olanlar"),
    price_level: int | None = Query(None, ge=1, le=4, description="#1 — fiyat segmenti"),
    user: CurrentUser = Depends(get_current_user),
):
    """Adı q'yu İÇEREN işletmeler + opsiyonel şehir filtresi + sıralama (name|rating|comments)."""
    pool = get_pool()
    rows = await br.search_by_name(pool, q, limit, offset, city=city, sort=sort,
                                   open_now=open_now, price_level=price_level)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# curated (ana sayfa rafları)   — /businesses/{id}'DEN ÖNCE tanımlı olmalı
# ---------------------------------------------------------------------------
@router.get("/businesses/curated", response_model=list[BusinessOut])
async def curated_businesses(
    kind: str = Query(pattern="^(top_rated|most_commented|rising|newest)$", description="Raf türü"),
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka; boş=Tümü"),
    limit: int = Query(10, ge=1, le=30),
    user: CurrentUser = Depends(get_current_user),
):
    """Ana sayfa rafı: top_rated | most_commented | rising. city verilmezse tüm iller ('Tümü').
    SABİT profil döner; oynak sayaçlar TAZE bindirilir (liste uçlarıyla aynı BusinessOut şekli)."""
    pool = get_pool()
    rows = await br.curated(pool, kind, city, limit)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# #5 — Toplu okuma (favori listesinin N+1 tuzağının çözümü)
#      /businesses/{id}'DEN ÖNCE tanımlı olmalı, yoksa "batch" bir id sanılır.
# ---------------------------------------------------------------------------
@router.get("/businesses/batch", response_model=list[BusinessOut])
async def businesses_batch(
    ids: str = Query(description="Virgülle ayrılmış işletme id'leri (en fazla 50)"),
    user: CurrentUser = Depends(get_current_user),
):
    """Verilen id'lerin profillerini TEK sorguda döner (WHERE business_id = ANY($1)).

    Favori listesi yalnızca target_id tutuyor (#5, user_db); mobil 20 favori için
    20 istek atmasın diye bu uç var. Bulunamayan id yanıtta yer almaz — silinmiş
    hedefi mobil listeden eler (dağıtık sistemde referans bütünlüğü okuma anında)."""
    parcalar = [p.strip() for p in ids.split(",") if p.strip()]
    if not parcalar:
        return []
    if len(parcalar) > 50:
        raise HTTPException(status_code=422, detail="En fazla 50 id gönderilebilir.")
    try:
        uuidler = [UUID(p) for p in parcalar]
    except ValueError:
        raise HTTPException(status_code=422, detail="id listesi geçersiz.")

    pool = get_pool()
    rows = await br.by_ids(pool, uuidler)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# internal — bir ildeki işletme id'leri (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# Menü servisinin şehir aggregator'ı çağırır (şehir → id'ler → menü filtresi).
# ---------------------------------------------------------------------------
@router.get("/internal/business-ids", dependencies=[Depends(require_internal_token)])
async def internal_business_ids(
    city: str = Query(min_length=1, max_length=2, description="Plaka kodu"),
    district: str | None = Query(None, max_length=80, description="İlçe adı (opsiyonel, #24)"),
):
    """İÇ UÇ — bir ildeki (ve istenirse ilçedeki) işletme id'lerini (UUID str listesi) döner."""
    ids = await br.ids_by_city(get_pool(), city, district)
    return [str(i) for i in ids]


# ---------------------------------------------------------------------------
# internal — mimari denetim: chatbot_ro'nun business_db'ye DOĞRUDAN bağlandığı
# services/chatbot/repository/business_repo.py'nin list_businesses/find_by_names/
# by_ids fonksiyonlarının YERİNİ alır. Chatbot artık bu ucu HTTP ile çağırır.
# ids/names TEK sorguda birleşir (N+1'e düşmesin diye) — chatbot tarafında üç ayrı
# repo fonksiyonu yerine tek uç.
# ---------------------------------------------------------------------------
@router.get(
    "/internal/businesses",
    dependencies=[Depends(require_internal_token)],
    response_model=list[BusinessOut],
)
async def internal_list_businesses(
    city: str | None = Query(None, min_length=1, max_length=2, description="Plaka kodu"),
    district: str | None = Query(None, max_length=80),
    ids: str | None = Query(None, description="Virgülle ayrılmış işletme id'leri"),
    names: str | None = Query(None, description="Virgülle ayrılmış işletme adları (tam eşleşme)"),
    text: str | None = Query(None, max_length=120, description="Ada göre içeren arama"),
    min_votes: int = Query(0, ge=0, description="siralama=puan iken minimum oy eşiği"),
    siralama: str = Query("puan", pattern="^(puan|oy|yorum|yeni|rastgele|ad)$"),
    limit: int = Query(5, ge=1, le=100),
):
    """İÇ UÇ — chatbot'un işletme tool'ları için filtrelenmiş+sıralanmış liste."""
    pool = get_pool()
    id_listesi: list[UUID] | None = None
    if ids:
        try:
            id_listesi = [UUID(p.strip()) for p in ids.split(",") if p.strip()]
        except ValueError:
            raise HTTPException(status_code=422, detail="id listesi geçersiz.")
    ad_listesi = [n for n in (p.strip() for p in names.split(",")) if n] if names else None

    rows = await br.internal_filter(
        pool, siralama=siralama, limit=limit, city=city, district=district,
        ids=id_listesi, names=ad_listesi, text=text, min_votes=min_votes,
    )
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# detail (+ tıklama)
@router.get("/businesses/discover", response_model=SearchResultOut)
async def discover(
    q: str | None = Query(default=None, max_length=120, description="İsimde ara"),
    city: str | None = Query(default=None, max_length=2),
    sort: str = Query("name", pattern="^(name|rating|comments|verified)$"),
    min_rating: float | None = Query(default=None, ge=0, le=5, description="En az ortalama puan"),
    open_now: bool = Query(False),
    price_level: int | None = Query(default=None, ge=1, le=4),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """#16 — Birleşik filtre + SIRALAMA ŞEFFAFLIĞI.

    Mevcut `search`/`nearby`/`curated` uçları duruyor (mobil onları kullanmaya devam
    edebilir); bu uç hepsinin filtrelerini TEK yerde birleştiriyor ve fazladan bir şey
    yapıyor: **neye göre sıralandığını SÖYLÜYOR**.

    Rakiplerin hiçbirinde sıralama şeffaflığı yok. "Puana göre sıralı (en az 1 oy)"
    etiketi ucuz ama dürüst: kullanıcı 4.9'luk bir yerin neden 4.7'nin altında
    olduğunu anlayabiliyor.

    Sıralama adı WHITELIST'ten çözülür (`_SEARCH_SORT`) — asla doğrudan SQL'e girmez.
    """
    pool = get_pool()
    rows = await br.search_by_name(
        pool, q or "", limit, offset, city=city, sort=sort,
        open_now=open_now, price_level=price_level,
    )
    items = await _attach_stats(pool, [dict(r) for r in rows])

    # min_rating UYGULAMA KATMANINDA: sayaçlar business_stats'ta ve _attach_stats
    # onları SORGUDAN SONRA bindiriyor. SQL'e taşımak sayaç JOIN'ini her filtreye
    # yaymak demekti; bu ölçekte kazancı yok, karmaşıklığı çok.
    if min_rating is not None:
        items = [i for i in items if (i.get("display_star") or 0) >= min_rating]

    return {
        "filters": {
            "sort": sort,
            "sort_label": br.sort_aciklama(sort),
            "city": city,
            "open_now": open_now,
            "price_level": price_level,
            "min_rating": min_rating,
            "diet_tags": [],
            "total": len(items),
        },
        "items": items,
    }


# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}", response_model=BusinessOut)
async def get_business(
    business_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """İşletme detayı. SABİT profil CACHE'ten gelir (yoksa DB→cache); OYNAK sayaçlar
    business_stats'tan TAZE + her görüntülemede count_clicks artar. Böylece profil cache'i,
    tık/yıldız/yorum/labels değişse de bayatlamaz (yalnızca PATCH invalidate eder)."""
    pool = get_pool()
    key = _profile_key(str(business_id))

    # 1) SABİT profil: cache-aside.
    profile = await cache.get_json(key)
    if profile is None:                                   # cache MISS → DB'den çek + cache'e yaz
        row = await br.get_business_by_id(pool, business_id)
        if row is None:
            raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
        profile = _profile_to_cache(row)
        await cache.set_json(key, profile, _PROFILE_TTL)

    # 2) OYNAK sayaçlar: tıkı say + güncel stats'ı al (cache'siz). Stats yoksa (profil silinmiş) 404.
    stats = await br.click_and_get_stats(pool, business_id)
    if stats is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    # #20 — görüntülemeyi gün/saat kovasına da düş. BEST-EFFORT: bu satır patlasa
    # bile sayfa açılmalı. KİM olduğu HİÇ yazılmıyor, yalnızca sayaç artıyor —
    # gezinme geçmişi tutmak istemiyoruz (KVKK).
    try:
        await qa.record_view(pool, business_id)
    except Exception as e:
        logger.warning("goruntuleme kaydedilemedi (sayfa yine de acildi): %s", e)

    merged = dict(profile)
    for f in _STAT_FIELDS:
        merged[f] = stats[f]
    _guven_bindir(merged)
    # #56 — hijyen uyarısı: yalnız DETAY ucunda hesaplanır (liste/arama'da her satır
    # için ayrı sorgu pahalı olurdu), best-effort (patlarsa sayfa yine açılır).
    try:
        merged["hijyen_uyarisi"] = await br.hijyen_uyarisi(pool, business_id)
    except Exception as e:
        logger.warning("hijyen uyarisi hesaplanamadi (sayfa yine de acildi): %s", e)
        merged["hijyen_uyarisi"] = False
    # #60 — canlı doluluk: aynı desen (yalnız detay ucu, best-effort).
    try:
        merged["aktif_checkin"] = await br.aktif_checkin_sayisi(pool, business_id)
    except Exception as e:
        logger.warning("aktif checkin sayisi hesaplanamadi (sayfa yine de acildi): %s", e)
        merged["aktif_checkin"] = 0
    return _profili_duzenle(merged)   # open_now HER YANITTA yeniden hesaplanır (cache'ten gelmez)


# ---------------------------------------------------------------------------
# update (yalnızca sahibi)
# ---------------------------------------------------------------------------
@router.patch("/businesses/{business_id}", response_model=BusinessOut)
async def update_business(
    business_id: UUID,
    body: BusinessUpdate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Profil güncelle. Sahiplik: token'daki sub, düzenlenen id ile aynı olmalı (yoksa 403)."""
    if str(business_id) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi işletmeni düzenleyebilirsin.")

    pool = get_pool()
    current = await br.get_business_by_id(pool, business_id)
    if current is None:
        raise HTTPException(status_code=404, detail="İşletme profili bulunamadı.")

    # Kısmi PATCH: yalnızca gönderilen alanlar mevcudun üzerine yazılır.
    patch = body.model_dump(exclude_unset=True)
    if "opening_hours" in patch:
        hata = saatler.gecerli_mi(patch["opening_hours"])
        if hata:
            raise HTTPException(status_code=422, detail=hata)
        patch["opening_hours"] = (
            json.dumps(patch["opening_hours"], ensure_ascii=False)
            if patch["opening_hours"] is not None else None
        )
    merged = {
        "business_name": patch.get("business_name", current["business_name"]),
        "description":   patch.get("description",   current["description"]),
        "city":          patch.get("city",          current["city"]),
        "district":      patch.get("district",      current["district"]),
        "address":       patch.get("address",       current["address"]),
        "latitude":      patch.get("latitude",      current["latitude"]),
        "longitude":     patch.get("longitude",     current["longitude"]),
        "profile_photo": patch.get("profile_photo", current["profile_photo"]),
        # --- #1 (mevcut satırdaki değer olduğu gibi korunur; JSONB metin olarak taşınır) ---
        "phone":         patch.get("phone",         current["phone"]),
        "website":       patch.get("website",       current["website"]),
        "price_level":   patch.get("price_level",   current["price_level"]),
        "opening_hours": patch.get("opening_hours", current["opening_hours"]),
        "amenities":     patch.get("amenities",     list(current["amenities"] or [])),
        # Faz 8 (#64): mesajlaşma anahtarı. Gönderilmediyse mevcut değer korunur.
        "messaging_enabled": patch.get("messaging_enabled", current["messaging_enabled"]),
    }
    row = await br.update_business(pool, business_id, **merged)
    await cache.delete(_profile_key(str(business_id)))   # profil değişti → cache'i düşür
    if merged["messaging_enabled"] != current["messaging_enabled"]:
        # Açık sohbet ekranları girişi hemen kilitlesin/açsın (sohbetler message_db'de).
        await message_client.mesajlasma_durumu_bildir(business_id, merged["messaging_enabled"])
    return (await _attach_stats(pool, [dict(row)]))[0]   # oynak sayaçları yansıt


# ---------------------------------------------------------------------------
# star (işletmeye yıldız — her giriş yapmış hesap)   — ortalama SENKRON hesaplanmaz (event → Rating Worker)
# ---------------------------------------------------------------------------
# #19 — Soru-Cevap
#
# #1'in (statik profil) DİNAMİK tamamlayıcısı: profil alanı olmayan her sorunun
# cevabı buraya düşer. Ayrıca chatbot için bedava RAG verisi üretir.
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/questions", response_model=list[QuestionOut])
async def list_questions(
    business_id: UUID,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
):
    """Sorular + cevapları TEK sorguda (N+1 kırıldı; cevaplar JSON dizisi olarak gömülü)."""
    rows = await qa.questions_with_answers(get_pool(), business_id, limit, offset)
    return [dict(r) | {"answers": json.loads(r["answers"])} for r in rows]


@router.post("/businesses/{business_id}/questions", status_code=201, response_model=QuestionOut)
async def ask_question(
    business_id: UUID,
    body: QuestionCreate,
    user: CurrentUser = Depends(YORUM_LIMITI),   # #4 — soru da yazma sayılır
):
    """Soru sorar. İşletmeye bildirim gider (#13)."""
    pool = get_pool()
    if await br.get_business_by_id(pool, business_id) is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    row = await qa.ask(pool, business_id, UUID(user.user_id), body.question)
    try:
        await event_bus.publish(
            event_bus.STREAM_PUSH,
            {"type": event_bus.EVENT_PUSH_NEW_COMMENT, "recipient_id": str(business_id),
             "title": "Yeni soru", "body": _bildirim_ozeti(body.question),
             "business_id": str(business_id), "question_id": str(row["question_id"])},
        )
    except Exception as e:
        logger.warning("soru bildirimi yayınlanamadı (soru yine de kaydedildi): %s", e)
    return dict(row) | {"answers": []}


@router.post("/questions/{question_id}/answers", status_code=201, response_model=AnswerOut)
async def answer_question(
    question_id: UUID,
    body: AnswerCreate,
    user: CurrentUser = Depends(YORUM_LIMITI),
):
    """Soruyu cevaplar. HERKES cevaplayabilir (Google Maps Q&A gibi) — ama işletmenin
    cevabı ROZETLİ görünür ve listede önce gelir.

    Neden herkes: çoğu soruyu ("otopark var mı?") oraya gitmiş bir müşteri
    işletmeden daha hızlı cevaplar. İşletmeyi tek kaynak yapmak, soruların çoğunu
    cevapsız bırakırdı."""
    pool = get_pool()
    soru = await pool.fetchrow(
        "SELECT business_id, asker_id FROM business_questions WHERE question_id = $1",
        question_id,
    )
    if soru is None:
        raise HTTPException(status_code=404, detail="Soru bulunamadı.")

    is_owner = str(soru["business_id"]) == user.user_id
    row = await qa.answer(pool, question_id, UUID(user.user_id), body.answer, is_owner)
    if row is None:
        raise HTTPException(status_code=404, detail="Soru bulunamadı.")

    # Soruyu SORANA bildir (kendine bildirim gitmesin)
    if str(soru["asker_id"]) != user.user_id:
        try:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {"type": event_bus.EVENT_PUSH_COMMENT_REPLY,
                 "recipient_id": str(soru["asker_id"]),
                 "title": "Sorun cevaplandı", "body": _bildirim_ozeti(body.answer),
                 "business_id": str(soru["business_id"]), "question_id": str(question_id)},
            )
        except Exception as e:
            logger.warning("cevap bildirimi yayınlanamadı: %s", e)
    return dict(row)


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(question_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Soruyu siler — yalnızca SORANI. Cevaplar CASCADE ile gider."""
    if not await qa.delete_question(get_pool(), question_id, UUID(user.user_id)):
        raise HTTPException(status_code=404, detail="Soru bulunamadı ya da sana ait değil.")


# ---------------------------------------------------------------------------
# #21 — Doğrulanmış işletme sahipliği
#
# NEDEN GEREKLİ: #3 (moderasyon) ve #12 (panel) DOĞRULANMAMIŞ sahiplik üstünde
# durursa anlamsız — biri başkasının işletmesini yönetiyor olabilir.
#
# YÖNTEM: işletmenin kendi e-postasına kod. SMS daha güçlü olurdu ama sağlayıcı
# (para + hesap) gerektiriyor; mail akışı (stream:mail) ZATEN VAR → bedava.
# ---------------------------------------------------------------------------
@router.post("/businesses/verify/start", response_model=VerifyStartOut)
async def start_verification(user: CurrentUser = Depends(require_role("business"))):
    """Doğrulama kodu gönderir (Mail Worker üzerinden).

    E-posta ADRESİ auth_db'de; buraya event'te taşınmıyor — Mail Worker onu
    Auth'un internal ucundan çözüyor (mevcut `mail.welcome` deseninin aynısı)."""
    kod = qa.uret_kod()
    await qa.start_verification(get_pool(), UUID(user.user_id), kod)

    try:
        await event_bus.publish(
            event_bus.STREAM_MAIL,
            {"type": event_bus.EVENT_MAIL_VERIFICATION, "sub_id": user.user_id, "code": kod},
        )
    except Exception:
        # Kuyruk yoksa kod ASLA gitmez → kullanıcı boşuna bekler. Burada
        # best-effort YETMEZ (auth'taki C2 kararının aynısı): 503 dönüyoruz.
        raise HTTPException(status_code=503, detail="Kod gönderilemedi, tekrar dene.")
    return {"message": "Doğrulama kodu e-posta adresine gönderildi."}


@router.post("/businesses/verify/confirm", response_model=VerifyStartOut)
async def confirm_verification(
    body: VerifyConfirmIn, user: CurrentUser = Depends(require_role("business")),
):
    """Kodu doğrular ve işletmeyi 'doğrulanmış' işaretler."""
    sonuc = await qa.confirm_verification(get_pool(), UUID(user.user_id), body.code)
    mesajlar = {
        "yok": (404, "Bekleyen bir doğrulama yok. Önce kod iste."),
        "suresi_doldu": (410, "Kodun süresi doldu. Yeni kod iste."),
        "cok_deneme": (429, "Çok fazla yanlış deneme. Yeni kod iste."),
        "yanlis": (400, "Kod hatalı."),
    }
    if sonuc != "ok":
        kod, mesaj = mesajlar[sonuc]
        raise HTTPException(status_code=kod, detail=mesaj)

    # Profil cache'i bayat kaldı: verified_at değişti.
    await cache.delete(_profile_key(str(user.user_id)))
    return {"message": "İşletmen doğrulandı."}


# ---------------------------------------------------------------------------
# #20 — Popüler saatler
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/popular-hours", response_model=list[PopularHourOut])
async def popular_hours(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Gün/saat yoğunluğu (0-100 normalize).

    ⚠️ Bu İLGİ yoğunluğudur, GERÇEK DOLULUK DEĞİL — sayfa görüntülemelerinden
    üretiliyor. Arayüzde de böyle etiketlenmeli; jürinin ilk soracağı şey bu.
    Google check-in'den üretiyor, biz görüntülemeden; farkı söylemek özelliği
    zayıflatmıyor, DÜRÜST kılıyor.

    Faz 10: işletme çalışanlarıyla doluluk giriyorsa ve ≥ 7 farklı güne yayılan örnek
    varsa GERÇEK doluluk döner (`kaynak: "gercek"`); yoksa ilgi verisi (`kaynak: "ilgi"`)."""
    pool = get_pool()
    gercek = await doluluk_repo.gercek_populer_saatler(pool, business_id)
    if gercek is not None:
        return [{**g, "kaynak": "gercek"} for g in gercek]
    return [{**h, "kaynak": "ilgi"} for h in await qa.popular_hours(pool, business_id)]


# ---------------------------------------------------------------------------
# #35 — Kampanya / duyuru
#
# Süresi dolan kampanya SİLİNMEZ, yalnızca görünmez (expires_at filtresi).
# Silmek geçmişi yok ederdi ve silme işini yapacak bir cronjob gerektirirdi —
# proje kuralıyla yasak (iş mantığı event/worker ile, polling değil).
# ---------------------------------------------------------------------------
@router.get("/campaigns/feed", response_model=list[CampaignOut])
async def campaign_feed(
    limit: int = Query(20, ge=1, le=50),
    city: str | None = Query(default=None, max_length=2),
    bugun_biten: bool = Query(False, description="Yalnızca bugün süresi dolacak kampanyalar"),
    user: CurrentUser = Depends(get_current_user),
):
    """Ana akış: şu an yayında olan kampanyalar. İl verilirse ona göre süzülür.
    bugun_biten=true → mobil "Bugün biten" sekmesi (expires_at bugün içinde kalanlar).

    CACHE'LENMEZ: kampanya doğası gereği kısa ömürlü ve "az önce yayınlandı" olması
    değerinin bir parçası. 60 saniyelik bir cache bile "18:00'e kadar %20" duyurusunu
    18:01'de göstermeye devam edebilirdi."""
    rows = await c_repo.feed(get_pool(), limit, city, bugun_biten=bugun_biten)
    return [dict(r) for r in rows]


@router.get("/campaigns/yakinimda", response_model=list[CampaignOut])
async def campaign_yakinimda(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_m: int = Query(10_000, ge=100, le=100_000),
    limit: int = Query(20, ge=1, le=50),
    user: CurrentUser = Depends(get_current_user),
):
    """Yakınımdaki kampanyalar — mobil "Yakınımda" sekmesi. PostGIS mesafesi,
    `cekilis_yakinimdaki` deseninin aynısı (cekilis.py). Salt-okunur bir liste ucu;
    check-in'deki gibi konum doğruluğu kritik değil, yalnızca sıralama için kullanılır.

    CACHE'LENMEZ (feed'in aynı gerekçesi) — kısa ömürlü kampanya, taze mesafe."""
    rows = await c_repo.nearby(get_pool(), lat, lng, radius_m, limit)
    return [dict(r) for r in rows]


@router.get("/businesses/{business_id}/campaigns", response_model=list[CampaignOut])
async def business_campaigns(
    business_id: UUID, user: CurrentUser = Depends(get_current_user),
):
    """İşletme sayfasındaki aktif duyurular."""
    rows = await c_repo.active_for_business(get_pool(), business_id)
    return [dict(r) for r in rows]


@router.get("/campaigns/mine", response_model=list[CampaignOut])
async def my_campaigns(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_role("business")),
):
    """İşletmenin kendi kampanyaları — SÜRESİ DOLMUŞLAR DÂHİL.

    Geçmişi görebilmek işletme için değerli: "geçen ay hangi duyuruyu yapmıştım,
    ne kadar tuttu" sorusunun cevabı burada."""
    rows = await c_repo.list_own(get_pool(), UUID(user.user_id), limit, offset)
    return [dict(r) for r in rows]


@router.post("/campaigns", status_code=201, response_model=CampaignOut)
async def create_campaign(
    body: CampaignCreate,
    user: CurrentUser = Depends(require_role("business")),
):
    """Duyuru yayınlar ve daha önce bu işletmeyle ETKİLEŞMİŞ kullanıcılara bildirir.

    ⚠️ "Yakındaki herkese" DEĞİL: kullanıcının konumunu sürekli takip etmiyoruz ve
    etmemeliyiz (konum yalnız check-in anında, kullanıcının açık eylemiyle alınıyor).
    Buradaki "yakınlık" coğrafi değil İLGİSEL — daha önce bu işletmeye oy vermiş ya da
    yorum yazmış kişi. Hem gizlilik açısından dürüst hem bildirimi alakalı kılıyor;
    rastgele bir reklamdan farkı bu.
    """
    if body.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Bitiş zamanı gelecekte olmalı.")

    pool = get_pool()
    row = await c_repo.create(pool, UUID(user.user_id), body.title, body.body, body.expires_at)

    # #13 — bildirim (best-effort; kampanya yayınlandı, bildirim gitmese de duruyor)
    try:
        alicilar = await c_repo.followers_nearby(pool, UUID(user.user_id), 0)
        for alici in alicilar:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_CAMPAIGN,
                    "recipient_id": alici,
                    "title": "Yeni kampanya",
                    "body": _bildirim_ozeti(body.title),
                    "business_id": str(user.user_id),
                    "campaign_id": str(row["campaign_id"]),
                },
            )
    except Exception as e:
        logger.warning("kampanya bildirimi yayınlanamadı (kampanya yine de yayında): %s", e)

    return dict(row)


@router.delete("/campaigns/{campaign_id}", status_code=204)
async def delete_campaign(
    campaign_id: UUID, user: CurrentUser = Depends(require_role("business")),
):
    """Duyuruyu kaldırır. Sahiplik SQL'de (`AND business_id = $2`)."""
    if not await c_repo.delete(get_pool(), campaign_id, UUID(user.user_id)):
        raise HTTPException(status_code=404, detail="Kampanya bulunamadı.")


# ---------------------------------------------------------------------------
# #46-#47 — Check-in (ziyaret doğrulaması)
#
# AKIŞ: Kullanıcı restoranda "Buradayım" der (isterse masadaki QR'ı da okutur) →
# sunucu mesafeyi ÖLÇER → 24 saatlik ziyaret kaydı açılır → kullanıcı EVDE, akşam
# yorumunu yazar ve o yorum DOĞRULANMIŞ sayılır.
#
# Neden "yazarken yakın ol" değil de bu: yorumların çoğu evde yazılır. Katı kural,
# GPS taklidi yapan kararlı kötü niyetliyi durdurmaz ama paket servis müşterisini,
# akşam yazmak isteyeni ve AVM'de GPS'i şaşan GERÇEK müşteriyi engellerdi.
# ---------------------------------------------------------------------------
@router.get("/businesses/me/qr", response_model=QrOut)
async def my_business_qr(user: CurrentUser = Depends(require_role("business"))):
    """İşletmenin masaya yapıştıracağı QR'ın içeriği. Görseli mobil çizer (ZXing).

    QR SABİTTİR — bir kez basılır, bir daha değişmez. Dönen/TOTP QR reddedildi:
    ekran ya da tablet gerektirir, bir esnaf lokantasının masasında öyle bir cihaz yok.

    "Fotoğrafı çekilip paylaşılırsa?" — zararsız: QR tek başına yetmez, check-in
    ayrıca KONUM da ister. Evdeki kişi metne sahip olsa da mesafe testini geçemez.
    Sabit sırrı, değişken konum korur.
    """
    try:
        payload = qr_sign.build_payload(user.user_id)
    except ValueError:
        # Sır yapılandırılmamış. Sahte/boş QR üretmek doğrulamayı sessizce kapatmak
        # olurdu → fail-closed (shared/internal_auth.py ile aynı çizgi).
        raise HTTPException(status_code=503, detail="QR imzalama yapılandırılmamış.")
    return {
        "business_id": UUID(user.user_id),
        "payload": payload,
        "signature": qr_sign.sign(user.user_id),
    }


@router.post("/businesses/{business_id}/check-in", response_model=CheckInOut)
async def create_check_in(
    business_id: UUID,
    body: CheckInCreate,
    user: CurrentUser = Depends(CHECKIN_LIMITI),   # #49 — kimlik de buradan gelir
):
    """"Buradayım". Mesafeyi SUNUCU ölçer; istemcinin "yakınım" iddiasına güvenilmez.

    409 → uzaktasın / sahte konum / hassasiyet düşük. Neden 409: 422 FastAPI'nin kendi
    doğrulama gövdesiyle karışırdı, 403 bir yetki sorunu değil — bu bir DURUM ÇAKIŞMASI:
    "iddia ettiğin yerde değilsin".
    """
    if str(business_id) == user.user_id:
        raise HTTPException(status_code=403, detail="Kendi işletmene check-in yapamazsın.")

    # #49 — iki ucuz fren. İkisi de dürüst kullanıcıyı zorlamaz.
    if body.is_mock:
        raise HTTPException(status_code=409, detail="Sahte konum algılandı; ziyaret doğrulanamaz.")
    if body.accuracy_m is not None and body.accuracy_m > settings.checkin_max_accuracy_m:
        raise HTTPException(status_code=409,
                            detail="Konum hassasiyeti düşük. Açık alana çıkıp tekrar dene.")

    pool = get_pool()

    # QR varsa kademe 2. İmza SUNUCUDA doğrulanır ve b= alanı istenen işletmeyle
    # eşleşmek zorunda — başkasının/rastgele QR'la buraya check-in yapılamasın.
    #
    # BİLEREK aktif-ziyaret kısayolundan (aşağıda) ÖNCE duruyor: sırayı tersine
    # çevirirsek, zaten aktif bir ziyareti olan kullanıcı GEÇERSİZ bir QR ile bile
    # "başarılı" yanıt alırdı — kısayol QR'ı hiç görmeden dönerdi. Bu tam olarak
    # canlıda yakalanan hataydı: rastgele/bozuk QR "kabul ediliyor" gibi görünüyordu
    # çünkü aslında hiç değerlendirilmiyordu.
    level = br.LEVEL_LOCATION
    if body.qr_payload:
        cozum = qr_sign.parse_payload(body.qr_payload)
        if cozum is None or cozum[0] != str(business_id) or not qr_sign.verify(*cozum):
            raise HTTPException(status_code=403,
                                detail="QR kodu bu işletmeye ait değil ya da geçersiz.")
        level = br.LEVEL_QR

    # Aktif ziyaret varsa YENİ SATIR AÇMA, SÜREYİ UZATMA (idempotent).
    # Uzatsaydık evden 23. saatte tekrar dokunup sonsuza dek doğrulanmış kalmak mümkün
    # olurdu. Yeni satır için zaten yakınlık şartı var — evden gelen istek 409 alır.
    mevcut = await br.open_check_in(pool, business_id, UUID(user.user_id))
    if mevcut is not None:
        kalan = int((mevcut["expires_at"] - datetime.now(timezone.utc)).total_seconds())
        return {
            "check_in_id": mevcut["check_in_id"], "business_id": business_id,
            "level": mevcut["level"], "created": False,
            "created_at": mevcut["created_at"], "usable_from": mevcut["usable_from"],
            "expires_at": mevcut["expires_at"], "distance_m": 0.0,
            "seconds_left": max(kalan, 0),
        }

    mesafe = await br.measure_distance(pool, business_id, body.latitude, body.longitude)
    if mesafe is None:
        raise HTTPException(status_code=404,
                            detail="İşletme bulunamadı ya da konumu tanımlı değil.")
    if mesafe > settings.checkin_radius_m:
        raise HTTPException(
            status_code=409,
            detail=f"İşletmeye çok uzaktasın (~{mesafe_yazi(mesafe)}). Yaklaşıp tekrar dene.",
        )

    row = await br.create_check_in(
        pool, business_id, UUID(user.user_id),
        level=level, lat=body.latitude, lng=body.longitude,
        distance_m=mesafe, accuracy_m=body.accuracy_m,
        window_hours=settings.checkin_window_hours,
        dwell_minutes=settings.checkin_dwell_minutes,
    )
    kalan = int((row["expires_at"] - datetime.now(timezone.utc)).total_seconds())
    return {
        "check_in_id": row["check_in_id"], "business_id": business_id,
        "level": row["level"], "created": True,
        "created_at": row["created_at"], "usable_from": row["usable_from"],
        "expires_at": row["expires_at"], "distance_m": round(mesafe, 1),
        "seconds_left": max(kalan, 0),
    }


@router.get("/businesses/{business_id}/my-check-in", response_model=CheckInStatusOut)
async def my_check_in(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Mobilin "Buradayım" kartı için: aktif mi, ne kadar kaldı, bekleme bitti mi."""
    row = await br.active_check_in(get_pool(), business_id, UUID(user.user_id))
    if row is None:
        return {"active": False}
    simdi = datetime.now(timezone.utc)
    return {
        "active": True,
        "check_in_id": row["check_in_id"],
        "level": row["level"],
        "usable_from": row["usable_from"],
        "expires_at": row["expires_at"],
        "seconds_left": max(int((row["expires_at"] - simdi).total_seconds()), 0),
        "seconds_until_usable": max(int((row["usable_from"] - simdi).total_seconds()), 0),
    }


@router.get("/internal/user-activity/{user_id}", dependencies=[Depends(require_internal_token)])
async def internal_user_activity(user_id: UUID):
    """IC UC — User Service cagirir (#34). Kullanicinin isletme tarafindaki sayaclari."""
    return await br.user_activity(get_pool(), user_id)


@router.get("/internal/active-check-in", dependencies=[Depends(require_internal_token)])
async def internal_active_check_in(user_id: UUID, business_id: UUID):
    """İÇ UÇ — Menu servisi çağırır (menu_db'de ne check-in ne konum var).

    Boolean DEĞİL KİMLİK döner: menü kotası (#49) check_in_id üzerinden sayılıyor ve
    "bu yorumu hangi ziyaret yetkilendirdi" denetim izi ancak id ile mümkün.

    Çağıran bu uca ulaşamazsa oyu YİNE KAYDEDER ama kademe 0 yazar — fail-open
    yazmada, fail-closed rozette (gerekçe: services/menu/routers/menu.py).
    """
    row = await br.active_check_in(get_pool(), business_id, user_id)
    if row is None:
        return {"active": False, "check_in_id": None, "level": 0}
    return {
        "active": True,
        "check_in_id": str(row["check_in_id"]),
        "level": row["level"],
        "expires_at": row["expires_at"].isoformat(),
    }


# ---------------------------------------------------------------------------
@router.post("/businesses/{business_id}/star")
async def rate_business(
    business_id: UUID,
    body: StarRequest,
    user: CurrentUser = Depends(OY_LIMITI),   # #4: hesap bazlı hız sınırı
):
    """Bir işletmeye yıldız verir (0–5). HEM user HEM business hesabı verebilir (v1 paritesi:
    eski projede rol kısıtı yoktu). Kullanıcı başına TEK oy (upsert). Ortalama burada hesaplanmaz:
    business_stars'a yazılır + stream:star'a event bırakılır → Rating Worker yeniden hesaplar.
    Kendine puan YASAK (işletme kendi sayfasını puanlayamaz → şişirme/istismar engeli)."""
    if str(business_id) == user.user_id:
        raise HTTPException(status_code=403, detail="Kendi işletmene puan veremezsin.")
    pool = get_pool()
    if await br.get_business_by_id(pool, business_id) is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    # #48 — dönen kademe: aktif check-in varsa oy DOĞRULANMIŞ, yani ortalamaya girer.
    # Yanıtta geri veriyoruz ki mobil ikinci bir istek atmadan rozeti gösterebilsin.
    kademe = await br.upsert_star(pool, business_id, UUID(user.user_id), body.star_value)

    # Event: {source, target_id} — değeri TAŞIMAZ; worker sahibinden yeniden hesaplar (best-effort).
    #
    # (my-star ucu aşağıda — kullanıcının kendi oyunu okur.)
    try:
        await event_bus.publish(
            event_bus.STREAM_STAR,
            {"source": event_bus.SOURCE_BUSINESS, "target_id": str(business_id)},
        )
    except Exception as e:
        logger.warning("stream:star yayınlanamadı (yıldız yine de kaydedildi): %s", e)

    return {"verification_level": kademe}


# ---------------------------------------------------------------------------
# my-star (hesabın BU işletmeye verdiği oy) — her giriş yapmış hesap
# ---------------------------------------------------------------------------


@router.get("/businesses/{business_id}/my-star", response_model=MyStarOut)
async def get_my_star(
    business_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """Hesabın bu işletmeye verdiği yıldız (yoksa star_value=null). Mobil, sayfayı açınca önceki
    oyu dolu göstermek için çağırır. user + business ikisi de sorabilir. Sahiplik: sender = token
    sub (başkasının oyu görülmez)."""
    val = await br.get_user_star(get_pool(), business_id, UUID(user.user_id))
    return {"star_value": val}


# ---------------------------------------------------------------------------
# yorumlar (yaz / oku / sil) — her giriş yapmış hesap (user + business)
# ---------------------------------------------------------------------------
@router.post("/businesses/{business_id}/comment", status_code=201, response_model=CommentOut)
async def add_business_comment(
    business_id: UUID,
    body: CommentCreate,
    user: CurrentUser = Depends(YORUM_LIMITI),   # #4: hesap bazlı hız sınırı (kimlik de buradan gelir)
    idem: Idem = Depends(idempotent("business_comment")),   # #44
):
    """İşletmeye yorum yazar. count_comments artırılır + stream:comment'e event bırakılır
    (NLP Worker sonra labels'ı doldurur; best-effort). Ortalama/etiket burada HESAPLANMAZ.

    #23 + #46: yorum İKİ yoldan doğrulanabilir — (a) aktif check-in varsa (evden yazma),
    (b) yazarken zaten yakınsa. İkisi de aynı şeyi kanıtlar: kişi oradaydı."""
    # #44 — Aynı Idempotency-Key ile ikinci kez gelindiyse İLK YANIT dönülür.
    # Kötü ağda kullanıcı düğmeye iki kez basınca iki yorum yazılmasın.
    if (onceki := await idem.onceki_yanit()) is not None:
        return onceki

    pool = get_pool()
    if await br.get_business_by_id(pool, business_id) is None:
        # Damgayı bırak: işletme sonradan düzelirse aynı anahtarla tekrar denenebilsin.
        await idem.birak()
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    row = await br.add_comment(
        pool, business_id, UUID(user.user_id), body.comment, body.latitude, body.longitude,
        radius_m=settings.checkin_radius_m, photo_urls=body.photo_urls,
    )

    try:
        await event_bus.publish(
            event_bus.STREAM_COMMENT,
            {
                "source": event_bus.SOURCE_BUSINESS,
                "target_id": str(business_id),
                "comment_id": str(row["comment_id"]),
                "text": body.comment,   # NLP Worker doğrudan sınıflandırsın (ekstra sorgu yok)
            },
        )
    except Exception as e:
        logger.warning("stream:comment yayınlanamadı (yorum yine de kaydedildi): %s", e)

    # #13 — İşletmeye "yeni yorum" bildirimi. AYRI stream: bir FCM kesintisi
    # yorum akışını da NLP akışını da durdurmasın.
    #
    # Alıcı = business_id: bu projede işletmenin hesap kimliği ile business_id AYNI
    # (kişiselleştirmede `sub`'tan yazılıyor), o yüzden ayrıca çözmeye gerek yok.
    try:
        await event_bus.publish(
            event_bus.STREAM_PUSH,
            {
                "type": event_bus.EVENT_PUSH_NEW_COMMENT,
                "recipient_id": str(business_id),
                "body": _bildirim_ozeti(body.comment),
                "business_id": str(business_id),
                "comment_id": str(row["comment_id"]),
            },
        )
    except Exception as e:
        logger.warning("stream:push yayınlanamadı (yorum yine de kaydedildi): %s", e)

    yanit = dict(row)
    await idem.kaydet(yanit)
    return yanit


@router.get("/businesses/{business_id}/comments", response_model=list[CommentOut])
async def list_business_comments(
    business_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    sort: str = Query("new", pattern="^(new|helpful|trusted)$",
                      description="new = en yeni · helpful = faydalı bulunan (#2) · trusted = yerinde yazılan (#23)"),
    olumlu: bool = Query(False, description="Yalnız NLP'nin tamamen olumlu bulduğu yorumlar (ana sayfa balonu)"),
    user: CurrentUser = Depends(get_current_user),
):
    """İşletmenin GÖRÜNÜR yorumları (moderasyonda kaldırılanlar hariç) + faydalılık sayaçları
    + işletmenin cevabı + "yerinde yazıldı" rozeti. Yazar adı/avatarı MOBİLDE User servisinden
    sender_id ile çözülür (database-per-service — burada yalnızca sender_id döner)."""
    rows = await br.list_comments(
        get_pool(), business_id, limit, offset, sort=sort, viewer_id=UUID(user.user_id),
        olumlu=olumlu,
    )
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# #2 — yorum faydalılık oyu (her giriş yapmış hesap; KENDİ yorumuna oy YASAK)
# ---------------------------------------------------------------------------
@router.put("/comments/{comment_id}/vote", status_code=204)
async def vote_business_comment(
    comment_id: UUID,
    body: CommentVoteRequest,
    user: CurrentUser = Depends(OY_LIMITI),
):
    """Yorumu faydalı (+1) / faydasız (-1) işaretler; vote=0 → oyu GERİ ÇEKER.
    Kullanıcı başına tek oy (upsert). Kendi yorumuna oy verme YASAK — "kendi işletmene
    puan veremezsin" kuralının aynısı (şişirme engeli)."""
    pool = get_pool()
    row = await br.get_comment(pool, comment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["sender_id"]) == user.user_id:
        raise HTTPException(status_code=403, detail="Kendi yorumuna oy veremezsin.")

    if body.vote == 0:
        await br.delete_comment_vote(pool, comment_id, UUID(user.user_id))
    else:
        await br.upsert_comment_vote(pool, comment_id, UUID(user.user_id), body.vote)


# ---------------------------------------------------------------------------
# #3 — yorumu bildir (moderasyon kuyruğuna düşer)
# ---------------------------------------------------------------------------
@router.post("/comments/{comment_id}/report", status_code=204)
async def report_business_comment(
    comment_id: UUID,
    body: ReportCreate,
    user: CurrentUser = Depends(BILDIRIM_LIMITI),
):
    """Yorumu bildirir. Aynı kullanıcı aynı yorumu ikinci kez bildirirse yine 204 döner
    (idempotent) ama sayaç ARTMAZ — bildirim sayısı şişirilemez."""
    pool = get_pool()
    if await br.get_comment(pool, comment_id) is None:
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    await br.add_report(pool, comment_id, UUID(user.user_id), body.reason)


# ---------------------------------------------------------------------------
# #12 — işletmenin yoruma cevabı (YALNIZCA yorumun yazıldığı işletme)
# ---------------------------------------------------------------------------
@router.post("/comments/{comment_id}/reply", response_model=CommentOut)
async def reply_business_comment(
    comment_id: UUID,
    body: ReplyRequest,
    user: CurrentUser = Depends(require_role("business")),
):
    """Yoruma cevap yazar/günceller (reply=null → cevabı kaldırır).
    Sahiplik: yorumun business_id'si token sub'a eşit değilse 403 (mevcut desen)."""
    pool = get_pool()
    row = await br.get_comment(pool, comment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["business_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi işletmene gelen yoruma cevap verebilirsin.")

    guncel = await br.set_reply(pool, comment_id, body.reply)

    # #13 — Yorum SAHİBİNE "işletme cevap verdi" bildirimi.
    # Yalnızca cevap YAZILDIĞINDA (reply=null cevabı KALDIRIR; "cevabınız silindi"
    # diye bildirim göndermek kullanıcıya hiçbir şey kazandırmaz, rahatsız eder).
    if body.reply:
        try:
            await event_bus.publish(
                event_bus.STREAM_PUSH,
                {
                    "type": event_bus.EVENT_PUSH_COMMENT_REPLY,
                    "recipient_id": str(row["sender_id"]),   # yorumu YAZAN kişi
                    "body": _bildirim_ozeti(body.reply),
                    "business_id": str(row["business_id"]),
                    "comment_id": str(comment_id),
                },
            )
        except Exception as e:
            logger.warning("stream:push yayınlanamadı (cevap yine de kaydedildi): %s", e)

    return dict(guncel)


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def edit_business_comment(
    comment_id: UUID,
    body: CommentEditRequest,
    user: CurrentUser = Depends(YORUM_LIMITI),   # #4 — düzenleme de yazma sayılır
):
    """#22 — Yorumu düzenler. Yalnızca YAZARI.

    Sahiplik kontrolü SQL'de (`WHERE sender_id = $2`): önce okuyup sonra yazmak
    yerine tek sorguda yapılıyor — arada başkası yorumu silerse yarış durumu olmasın.
    Satır dönmezse yorum yok YA DA kullanıcı yazarı değil; ikisini ayırmak için
    ikinci bir sorgu gerekirdi ve bu, var olmayan bir yorumun varlığını sızdırırdı.

    Düzenlemeden sonra `classified=false` → `stream:comment`'e YENİDEN iş bırakılır:
    etiketler ESKİ metne göre kalmasın.
    """
    pool = get_pool()
    row = await br.edit_comment(
        pool, comment_id, UUID(user.user_id), body.comment, body.photo_urls,
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail="Yorum bulunamadı ya da bu yorum sana ait değil.",
        )

    # Metin değişti → etiketler yeniden hesaplanmalı (best-effort).
    # Yayınlanamazsa yorum düzenlenmiş kalır, yalnızca etiketleri boş görünür;
    # #42 mutabakat taraması bunu sonradan toparlar (classified=false kalmış olur).
    try:
        await event_bus.publish(
            event_bus.STREAM_COMMENT,
            {
                "source": event_bus.SOURCE_BUSINESS,
                "target_id": str(row["business_id"]),
                "comment_id": str(comment_id),
                "text": body.comment,
            },
        )
    except Exception as e:
        logger.warning("stream:comment yayınlanamadı (düzenleme yine de kaydedildi): %s", e)

    # business_id yalnız event'in hedefi için okundu; yanıt şeması onu taşımıyor
    # (CommentOut'ta yok) — sızdırmamak için çıkarıyoruz.
    yanit = dict(row)
    yanit.pop("business_id", None)
    return yanit


@router.delete("/businesses/{business_id}/comments/{comment_id}")
async def delete_business_comment(
    business_id: UUID,
    comment_id: UUID,
    user: CurrentUser = Depends(get_current_user),
):
    """Yorumu siler — yalnızca YAZARI (sender == token sub). count_comments düşürülür."""
    pool = get_pool()
    row = await br.get_comment(pool, comment_id)
    if row is None or str(row["business_id"]) != str(business_id):
        raise HTTPException(status_code=404, detail="Yorum bulunamadı.")
    if str(row["sender_id"]) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi yorumunu silebilirsin.")

    await br.delete_comment(pool, comment_id, business_id)
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# internal — yorum NLP etiketlerini yaz (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/comments/{comment_id}/classify",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def classify_comment_internal(comment_id: UUID, body: ClassifyRequest):
    """İÇ UÇ — NLP Worker çağırır. Yorumu (labels + classified=true) işaretler ve
    business_stats.labels[8]'e ekler. İdempotent: zaten sınıflandırılmışsa no-op."""
    await br.classify_comment(get_pool(), comment_id, body.labels)


# ---------------------------------------------------------------------------
# #65 — sosyal keşif: "arkadaşlarının puanı" ve arkadaş aktivitesi (Faz 8)
#
# Arkadaşlık message_db'de, yıldız business_db'de. CROSS-DB JOIN YOK: message
# servisinden id LİSTESİ alınır, sorgu burada kendi tablomuzda çalışır.
# Fail-soft: message erişilemezse liste boş gelir, uç 200 döner ve rozet çizilmez —
# sosyal süs yüzünden işletme sayfası düşmez.
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/friend-stars")
async def friend_stars(business_id: UUID, user: CurrentUser = Depends(require_role("user"))) -> dict:
    """Bu işletmeye ARKADAŞLARIN verdiği ortalama (+ son birkaçının oyu).

    Kimlik token'dan: "bana göre arkadaş" başkasının arkadaş listesiyle sorulamaz."""
    friend_ids = await message_client.arkadas_idleri(UUID(user.user_id))
    pool = get_pool()
    ozet = await sr.arkadas_yildizlari(pool, business_id, friend_ids)
    detay = await sr.arkadas_yildiz_detayi(pool, business_id, friend_ids)
    return {
        "business_id": str(business_id),
        "ortalama": (ozet["ortalama"] if ozet and ozet["adet"] else None),
        "adet": (ozet["adet"] if ozet else 0),
        "oylar": [
            {"user_id": str(r["sender_id"]), "star_value": r["star_value"],
             "updated_at": r["updated_at"].isoformat()}
            for r in detay
        ],
    }


@router.get("/social/friend-activity")
async def friend_activity(
    limit: int = Query(30, ge=1, le=100),
    user: CurrentUser = Depends(require_role("user")),
) -> list[dict]:
    """Arkadaşların son puan ve yorumları — tek sıralı akış.

    Kullanıcı ADLARI burada YOK (user_db'de): mobil, dönen user_id'leri
    `/user-api/internal/users/batch` ile tek istekte isme çevirir."""
    friend_ids = await message_client.arkadas_idleri(UUID(user.user_id))
    rows = await sr.arkadas_aktivitesi(get_pool(), friend_ids, limit)
    return [
        {"tur": r["tur"], "user_id": str(r["sender_id"]), "business_id": str(r["business_id"]),
         "business_name": r["business_name"], "profile_photo": r["profile_photo"],
         "star_value": r["star_value"], "comment": r["comment"],
         "olay_at": r["olay_at"].isoformat()}
        for r in rows
    ]


@router.get("/social/akis")
async def sosyal_akis(
    kapsam: str = Query("tumu", pattern="^(tumu|arkadaslar)$", description="tumu: sen + arkadaşlar"),
    dogrulanmis: bool = Query(False, description="yalnız konumla doğrulanmış yorumlar"),
    lat: float | None = Query(None, ge=-90, le=90),
    lng: float | None = Query(None, ge=-180, le=180),
    yazar: UUID | None = Query(None, description="tek kişinin kartları (halkaya dokununca)"),
    once: datetime | None = Query(None, description="imleç: bir önceki sayfanın `sonraki` değeri"),
    limit: int = Query(20, ge=1, le=50),
    user: CurrentUser = Depends(require_role("user")),
) -> dict:
    """Sosyal akış (Figma akış-B · seçim 2026-10-04): arkadaşların (ve kendinin) yorum kartları.

    "Takip" = arkadaşlık; ayrı takip grafiği bilinçli olarak yok (#9). Arkadaş listesi message
    servisinden id olarak gelir, kartlar business_db'den — cross-DB JOIN yok. Yazar ADLARI
    burada yok: mobil `/user-api/internal/users/batch` ile çözer (friend-activity ile aynı).
    `yazar` arkadaş değilse boş liste döner (başkasının akışı bu uçtan okunamaz)."""
    ben = UUID(user.user_id)
    arkadaslar = await message_client.arkadas_idleri(ben)
    yazarlar = list(arkadaslar) if kapsam == "arkadaslar" else [ben, *arkadaslar]
    if yazar is not None:
        yazarlar = [yazar] if yazar in yazarlar else []
    konum = (lat, lng) if lat is not None and lng is not None else None
    rows = await sr.akis(get_pool(), yazarlar, dogrulanmis=dogrulanmis, konum=konum,
                         once=once, limit=limit)
    ogeler = [
        {
            "comment_id": str(r["comment_id"]), "user_id": str(r["sender_id"]),
            "ben_miyim": r["sender_id"] == ben,
            "business_id": str(r["business_id"]), "business_name": r["business_name"],
            "district": r["district"], "city": r["city"], "business_photo": r["profile_photo"],
            "photo_urls": list(r["photo_urls"] or []),
            "verified_at_location": r["verified_at_location"],
            "star_value": r["star_value"],
            # Etiket ADI döner (indeks değil): sıralama br.LABEL_ADLARI'nda sabit, mobil ad→metin çevirir.
            "labels": [br.LABEL_ADLARI[i] for i in (r["labels"] or []) if 0 <= i < len(br.LABEL_ADLARI)]
                      if r["classified"] else [],
            "comment": r["comment"], "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]
    return {
        "ogeler": ogeler,
        "sonraki": ogeler[-1]["created_at"] if len(ogeler) == limit else None,
        "arkadas_sayisi": len(arkadaslar),
    }


@router.get("/social/oneriler")
async def sosyal_oneriler(
    limit: int = Query(6, ge=1, le=20),
    user: CurrentUser = Depends(require_role("user")),
) -> list[dict]:
    """Akış boşken "Takip etmeye başla" kartları: son 90 günün en çok yorum yazanları
    (kendin, arkadaşların ve silinmiş hesapların anonim kimliği hariç). Ad mobilde çözülür;
    "Takip et" düğmesi var olan arkadaşlık isteği ucunu (/message-api/friends/requests) çağırır."""
    ben = UUID(user.user_id)
    haric = [ben, ANONIM_KULLANICI, *await message_client.arkadas_idleri(ben)]
    rows = await sr.oneri_kisiler(get_pool(), haric, limit)
    return [{"user_id": str(r["sender_id"]), "yorum_sayisi": r["yorum_sayisi"]} for r in rows]


# ---------------------------------------------------------------------------
# internal — mesajlaşma ayarı (SERVİSLER-ARASI; gateway dışarı açmaz)
# ---------------------------------------------------------------------------
@router.get(
    "/internal/businesses/{business_id}/messaging",
    dependencies=[Depends(require_internal_token)],
)
async def internal_messaging_setting(business_id: UUID) -> dict:
    """İÇ UÇ — Message servisi "bu işletmeye yazılabilir mi" diye sorar.

    Ayar business_db'de (profilin parçası), sohbet message_db'de: cross-DB JOIN
    yerine tek alanlık HTTP sorusu. Message servisi yanıtı kısa süre önbellekler,
    böylece her mesajda buraya gelinmez.

    İşletme yoksa 404: olmayan bir işletmeye sohbet açılmamalı."""
    row = await br.get_business_by_id(get_pool(), business_id)
    if row is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")
    return {
        "business_id": str(business_id),
        "messaging_enabled": bool(row["messaging_enabled"]),
        "business_name": row["business_name"],
    }


# ---------------------------------------------------------------------------
# internal — businesses yıldız sayaçlarını yeniden hesapla (SERVİSLER-ARASI; dışarı açılmaz, JWT yok)
# ---------------------------------------------------------------------------
@router.post(
    "/internal/businesses/{business_id}/recompute-stats",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def recompute_business_stats(business_id: UUID):
    """İÇ UÇ — Rating Worker çağırır (menü'deki recompute-stats deseninin aynısı; gateway dışarı
    açmaz). businesses'ın yıldız sayaçlarını business_stars'tan yeniden üretir. YALNIZCA yıldız
    alanlarına dokunur (yorum/labels NLP Worker'ın; count_clicks detay görüntülemenin)."""
    await br.recompute_stats(get_pool(), business_id)


# ---------------------------------------------------------------------------
# #12 · #27 — İşletme paneli: istatistik + etiket trendi (YALNIZCA sahibi)
# ---------------------------------------------------------------------------
@router.get("/businesses/{business_id}/statistics", response_model=StatisticsOut)
async def business_statistics(
    business_id: UUID,
    days: int = Query(30, ge=1, le=365, description="Kaç günlük pencere"),
    weeks: int = Query(8, ge=1, le=52, description="#27 — etiket trendi kaç hafta"),
    user: CurrentUser = Depends(require_role("business")),
):
    """İşletme panelinin tek ucu. YENİ TABLO YOK — hepsi mevcut verilerden türetilir:
    özet sayaçlar business_stats'tan, histogram business_stars'tan, zaman serisi ve
    etiket trendi created_at sütunlarından.

    Sahiplik: sub != {id} ise 403. Bir işletme BAŞKA bir işletmenin panelini göremez —
    bu veri ticari olarak hassastır (kaç kişi baktı, kaç şikâyet geldi).

    ⚠️ Yemek istatistikleri BURADA YOK: menu_db'de ve cross-DB join YAPILMAZ.
    Mobil, Menu servisinin ucunu ayrıca çağırıp birleştirir."""
    if str(business_id) != user.user_id:
        raise HTTPException(status_code=403, detail="Yalnızca kendi istatistiklerini görebilirsin.")

    pool = get_pool()
    stats = await br.stats_for(pool, [business_id])
    s = stats.get(str(business_id))
    if s is None:
        raise HTTPException(status_code=404, detail="İşletme profili bulunamadı.")

    histogram = await br.star_histogram(pool, business_id)
    seri = await br.activity_timeseries(pool, business_id, days)
    trend = await br.label_trend(pool, business_id, weeks)
    cevapsiz = await br.unanswered_comments(pool, business_id)
    pencere = await br.window_summary(pool, business_id, days)

    tik = s["count_clicks"] or 0
    return StatisticsOut(
        business_id=business_id,
        days=days,
        average_star=s["average_star"],
        count_star=s["count_star"],
        count_comments=s["count_comments"],
        count_clicks=tik,
        labels=list(s["labels"]),
        unanswered_comments=cevapsiz,
        # Tık ile yorum arasındaki oran: çıplak sayaçlardan daha anlamlı tek gösterge.
        # %100 ile sınırlı: tohum/eski veride yorum sayısı görüntülenmeyi aşabiliyor
        # (count_clicks sonradan eklendi); oran anlamını yitirmesin.
        conversion_pct=min(100.0, round((s["count_comments"] / tik) * 100, 1)) if tik else 0.0,
        window_star_count=pencere["star_count"],
        window_average_star=(round(float(pencere["star_avg"]), 2)
                             if pencere["star_avg"] is not None else None),
        window_comment_count=pencere["comment_count"],
        star_histogram=[StarBucket(**dict(r)) for r in histogram],
        timeseries=[ActivityPoint(**dict(r)) for r in seri],
        label_trend=[LabelTrendPoint(**dict(r)) for r in trend],
    )


# ---------------------------------------------------------------------------
# Ödüllü reklam — müşteri tarafı yorum analizi (kilit Cache Redis'te, shared/odul.py)
# ---------------------------------------------------------------------------
_ANALIZ_HAFTA = 8


@router.get("/businesses/{business_id}/yorum-analizi", response_model=YorumAnaliziOut)
async def yorum_analizi(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """Bir işletmenin yorum etiketleri + 8 haftalık etiket trendi — kısa bir reklamla açılır.

    Kilit `odul:analiz:{sub}:{business_id}` anahtarında; user servisi yazar (SSV/talep),
    burası OKUR. User'a HTTP ile "açık mı" diye sorulmaz: aynı Cache Redis zaten ortak
    (#15 özetinin chatbot→business deseni) ve her ekran açılışına bir servis atlaması
    eklemenin karşılığı yok.

    Sahip kontrolü YOK (müşteri ucu). Hesap #12 istatistik ucuyla AYNI fonksiyonlardan
    (`stats_for`, `label_trend`) gelir: iki ekran aynı işletme için farklı sayı göstermesin.

    Sıra: önce işletme var mı (404), sonra kilit (403). Tersi olsaydı olmayan bir işletme
    için "reklam izle" denir, izlenen reklamın sonunda 404 çıkardı."""
    pool = get_pool()
    stats = await br.stats_for(pool, [business_id])
    s = stats.get(str(business_id))
    if s is None:
        raise HTTPException(status_code=404, detail="İşletme bulunamadı.")

    try:
        bitis = await odul.analiz_bitisi(user.user_id, str(business_id))
    except odul.OdulSistemiYok:
        raise HTTPException(status_code=503, detail="Ödül sistemi şu an kullanılamıyor, biraz sonra tekrar dene.")
    if bitis is None:
        raise HTTPException(
            status_code=403,
            detail="Bu analizi görmek için kısa bir reklam izle.",
            headers={"X-Odul-Gerekli": "yorum_analizi"},
        )

    trend = await br.label_trend(pool, business_id, _ANALIZ_HAFTA)
    return YorumAnaliziOut(
        business_id=business_id,
        labels=list(s["labels"]),
        label_trend=[LabelTrendPoint(**dict(r)) for r in trend],
        hafta=_ANALIZ_HAFTA,
        acik_bitis=bitis,
    )


# ---------------------------------------------------------------------------
# #15 — Yorum özeti (LLM). İSTEK YOLUNDA LLM ÇAĞRISI YOK: yalnızca cache okunur.
# ---------------------------------------------------------------------------
def _summary_key(business_id: str) -> str:
    """Chatbot servisi bu anahtara YAZAR, business servisi OKUR (ortak Cache Redis).

    Neden HTTP değil cache üzerinden: özet, kullanıcı isteğinden bağımsız olarak
    (yorum sınıflandırıldıktan sonra) üretiliyor. Business'ın chatbot'a senkron
    sorması, LLM gecikmesini istek yoluna geri sokardı."""
    return f"summary:business:{business_id}"


@router.get("/businesses/{business_id}/summary", response_model=SummaryOut)
async def business_summary(business_id: UUID, user: CurrentUser = Depends(get_current_user)):
    """İşletmenin yorumlarının LLM özeti — cache'ten ANINDA gelir.

    summary=null → henüz üretilmemiş (yeterli yorum yok / OpenAI anahtarı tanımsız).
    Bu bir hata değil; mobil bölümü hiç göstermez. #8'in sayısal şeridi zaten oradadır:
    sayaç *ne kadar* der, özet *ne* der."""
    veri = await cache.get_json(_summary_key(str(business_id)))
    if not veri:
        return SummaryOut(business_id=business_id, summary=None)
    return SummaryOut(
        business_id=business_id,
        summary=veri.get("summary"),
        based_on_comments=veri.get("based_on_comments", 0),
    )


# ---------------------------------------------------------------------------
# internal — #17: yakındaki işletme id'leri (Menu servisi "yakınımdaki lahmacuncular"
# sorusunu yanıtlarken çağırır; konum burada, kategori menu_db'de → cross-DB join YOK)
# ---------------------------------------------------------------------------
@router.get("/internal/business-ids-nearby", dependencies=[Depends(require_internal_token)])
async def internal_business_ids_nearby(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    radius_m: int = Query(5000, ge=1, le=200000),
    limit: int = Query(200, ge=1, le=500),
):
    """İÇ UÇ — yarıçap içindeki işletme id'leri, EN YAKIN önce."""
    ids = await br.ids_nearby(get_pool(), lat, lng, radius_m, limit)
    return [str(i) for i in ids]


# ---------------------------------------------------------------------------
# internal — Faz 12: grup kararı adaylarının özeti (message servisi çağırır; kararlar
# message_db'de, işletme bilgisi burada → cross-DB join YOK, toplu tek istek)
# ---------------------------------------------------------------------------
@router.get("/internal/karar/ozet", dependencies=[Depends(require_internal_token)])
async def internal_karar_ozet(ids: str = Query(min_length=1, max_length=2000)) -> list[dict]:
    """İÇ UÇ — ad, foto, ilçe, fiyat, görünen puan (#48), doluluk rozeti, rezervasyon açık mı.
    Bulunamayan id sessizce düşer (silinmiş işletme)."""
    try:
        idler = list(dict.fromkeys(UUID(x.strip()) for x in ids.split(",") if x.strip()))[:50]
    except ValueError:
        raise HTTPException(status_code=422, detail="Geçersiz işletme kimliği.")
    pool = get_pool()
    liste = await _attach_stats(pool, [dict(r) for r in await br.by_ids(pool, idler)])
    rozet = await doluluk_repo.rozetler(pool, idler)
    rez = await rezervasyon_repo.aktif_olanlar(pool, idler)
    alanlar = ("business_name", "profile_photo", "district", "city", "price_level",
               "latitude", "longitude", "display_star", "display_star_count", "display_star_source")
    return [
        {"business_id": str(r["business_id"]), **{k: r.get(k) for k in alanlar},
         "doluluk": rozet.get(str(r["business_id"])),
         "rezervasyon_aktif": str(r["business_id"]) in rez}
        for r in liste
    ]


# ---------------------------------------------------------------------------
# internal — mimari denetim: chatbot_ro'nun business_db'ye DOĞRUDAN bağlandığı
# business_repo.py'nin nearby(...) fonksiyonunun yerini alır. Yukarıdaki
# business-ids-nearby ile KARIŞTIRILMASIN: o yalnızca id döner (Menu servisi onu
# kullanıyor, şekli DEĞİŞTİRİLMEDİ — kod tekrarı yok, aynı br.list_nearby +
# public /nearby ucuyla BİREBİR AYNI repository çağrısı yeniden kullanılıyor).
# ---------------------------------------------------------------------------
@router.get(
    "/internal/businesses/nearby",
    dependencies=[Depends(require_internal_token)],
    response_model=list[BusinessNearbyOut],
)
async def internal_businesses_nearby(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    radius_m: int = Query(5000, ge=1, le=200000),
    limit: int = Query(20, ge=1, le=100),
):
    """İÇ UÇ — chatbot'un "yakınımdaki" sorusu için TAM kayıt (id değil profil + sayaç)."""
    pool = get_pool()
    rows = await br.list_nearby(pool, lat, lng, radius_m, limit)
    return await _attach_stats(pool, [dict(r) for r in rows])


# ---------------------------------------------------------------------------
# internal — mimari denetim: chatbot'un summary.py:_yorumlari_al fonksiyonunun
# yerini alır. Sorgu br.recent_comments_for_summary ZATEN VARDI (chatbot'un kendi
# sorgusuyla birebir aynı); burada yalnızca HTTP'ye açılıyor, yeni SQL YOK.
# ---------------------------------------------------------------------------
@router.get(
    "/internal/comments/{business_id}",
    dependencies=[Depends(require_internal_token)],
    response_model=InternalCommentsOut,
)
async def internal_comments(
    business_id: UUID,
    limit: int = Query(60, ge=1, le=200, description="chatbot summary.py MAX_YORUM ile aynı varsayılan"),
):
    """İÇ UÇ — en yeni GÖRÜNÜR yorumların metinleri (#15 yorum özeti için ham girdi)."""
    yorumlar = await br.recent_comments_for_summary(get_pool(), business_id, limit)
    return {"comments": yorumlar}


# ---------------------------------------------------------------------------
# internal — #3: moderasyon kuyruğu (dışarı açılmaz; gateway zaten 404 verir)
# ---------------------------------------------------------------------------
@router.get("/internal/reports", dependencies=[Depends(require_internal_token)])
async def internal_list_reports(
    status: str = Query("pending", pattern="^(pending|reviewed|removed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """İÇ UÇ — bildirim kuyruğu. Ayrı moderasyon SERVİSİ açılmadı: bir sütun +
    iki internal uç yeterli (faz1.md #3)."""
    rows = await br.list_reports(get_pool(), status, limit, offset)
    return [
        {
            "report_id": str(r["report_id"]),
            "comment_id": str(r["comment_id"]),
            "reporter_id": str(r["reporter_id"]),
            "business_id": str(r["business_id"]),
            "sender_id": str(r["sender_id"]),
            "reason": r["reason"],
            "status": r["status"],
            "comment": r["comment"],
            "comment_status": r["comment_status"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


@router.post(
    "/internal/reports/{report_id}/resolve",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_resolve_report(report_id: UUID, body: ResolveReportRequest):
    """İÇ UÇ — moderasyon kararı. 'removed' → yorum GİZLENİR (silinmez: etiket sayaçları
    geriye dönük bozulmasın) ve count_comments düşürülür. Zaten karara bağlanmış bildirim
    için tekrar çağrılırsa no-op (idempotent)."""
    await br.resolve_report(get_pool(), report_id, body.status)


# ---------------------------------------------------------------------------
# internal — #18: hesap silindiğinde işletme tarafını temizle (Account Worker çağırır)
# ---------------------------------------------------------------------------
@router.delete(
    "/internal/businesses/{business_id}",
    status_code=204,
    dependencies=[Depends(require_internal_token)],
)
async def internal_delete_business(business_id: UUID):
    """İÇ UÇ — KVKK silme akışının business_db ayağı. İDEMPOTENT: kayıt yoksa da 204.

    Yorumlar SİLİNMEZ, anonimleştirilir (karar: faz1.md #18). Profil cache'i de düşürülür,
    yoksa silinen işletme 24 saat daha cache'ten dönerdi."""
    await br.delete_business_data(get_pool(), business_id, ANONIM_KULLANICI)
    await cache.delete(_profile_key(str(business_id)), _summary_key(str(business_id)))
