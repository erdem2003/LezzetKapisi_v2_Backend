"""
business_db okuma katmanı — F3 (mimari denetim): artık burada SQL YOK.

ÖNCESİ: chatbot_ro ile business_db'ye DOĞRUDAN bağlanıp ham SQL çalıştırıyordu —
database-per-service ihlaliydi. SONRASI: business servisinin internal uçlarını
(`/business-api/internal/...`) HTTP ile çağırıyor; sorgu mantığı business servisine
TAŞINDI (services/business/repository/businesses_repo.py:internal_filter vb.), burada
yalnızca çağrı + eski chatbot parametre adlarının yeni uca çevrilmesi var.

TOOL KATMANI HİÇBİR ŞEY FARK ETMEZ: fonksiyon adları/imzaları/dönüş şekli AYNI kaldı
(business_tools.py, geo_tools.py, common.py tek satır değişmeden çağırmaya devam eder) —
yalnızca ilk parametre artık asyncpg pool değil, business servisine bağlı paylaşılan
httpx.AsyncClient (bkz. services/chatbot/db.py:business_http).

HATA YÖNETİMİ: `resp.raise_for_status()` — servis erişilemezse/5xx dönerse istisna
YUKARI FIRLAR, tıpkı eskiden `pool.fetch()`'in bağlantı hatasında fırlattığı gibi.
routers/chatbot.py:send_prompt zaten genel bir `except Exception` ile bunu yakalayıp
502 döndürüyor — burada ayrıca yutmak eski davranışı DEĞİŞTİRİRDİ.
"""

from uuid import UUID

import httpx

from shared.internal_token import internal_headers
from services.chatbot.repository.onbellek import onbellekli

_BASE = "/business-api/internal"


def _ids_param(ids) -> "str | None":
    return ",".join(str(i) for i in ids) if ids else None


async def _get(client: httpx.AsyncClient, path: str, params: "dict | None" = None):
    """İÇ UÇ çağrısı — internal token başlığı + None parametreleri ele (httpx None'ı
    query string'e yazmaz ama filtrelemek niyeti açıkça belli eder). Sonuç kısa süre
    önbelleklenir (repository/onbellek.py)."""
    temiz = {k: v for k, v in (params or {}).items() if v is not None}

    async def cagir():
        resp = await client.get(path, params=temiz, headers=internal_headers())
        resp.raise_for_status()
        return resp.json()

    return await onbellekli(path, temiz, cagir)


async def list_businesses(
    client: httpx.AsyncClient,
    *,
    siralama: str = "puan",
    limit: int = 5,
    plate: "str | None" = None,
    district: "str | None" = None,
    ids: "list[UUID] | None" = None,
    text: "str | None" = None,
    min_votes: int = 0,
) -> list[dict]:
    """Filtrelenmiş + sıralanmış işletme listesi. Tüm işletme tool'ları bunu kullanır.

    `plate` yerel isim korundu (chatbot'ta hep plaka koduyla anılıyordu); uçtaki
    karşılığı `city` query parametresidir (bkz. businesses.py:internal_list_businesses)."""
    if ids is not None and not ids:
        return []
    return await _get(client, f"{_BASE}/businesses", {
        "city": plate, "district": district, "ids": _ids_param(ids), "text": text,
        "min_votes": min_votes, "siralama": siralama, "limit": limit,
    })


async def find_by_names(client: httpx.AsyncClient, names: list[str]) -> list[dict]:
    """Ada göre işletme bulur (birden çok ad tek çağrıda) — `names` filtresi TAM eşleşme
    arar (server tarafında küçük harfe çevrilir); LLM birden çok işletmeyi karşılaştırırken
    hepsinin id'sini tek istekte alsın diye."""
    temiz = [n.strip() for n in names if n and n.strip()]
    if not temiz:
        return []
    return await _get(client, f"{_BASE}/businesses", {
        "names": ",".join(temiz), "limit": len(temiz),
    })


async def by_ids(client: httpx.AsyncClient, business_ids: list[UUID]) -> list[dict]:
    if not business_ids:
        return []
    return await _get(client, f"{_BASE}/businesses", {
        "ids": _ids_param(business_ids), "limit": len(business_ids),
    })


# ---------------------------------------------------------------------------
# Konum (PostGIS)
# ---------------------------------------------------------------------------
async def nearby(client: httpx.AsyncClient, lat: float, lng: float, radius_m: int, limit: int) -> list[dict]:
    """Verilen noktanın `radius_m` metre çevresindeki işletmeler, YAKINDAN UZAĞA.

    Uç mesafeyi `mesafe_m` adıyla döner (business servisinin BusinessNearbyOut'u —
    check-in/çekiliş uçlarıyla AYNI adlandırma). Chatbot tool'larının/testlerinin
    beklediği alan adı `distance_m` (eski SQL'deki isim) — sözleşme değişmesin diye
    burada YENİDEN ADLANDIRILIYOR."""
    # Konum ~110 m'ye yuvarlanır (3 ondalık): yakın konumdan gelen sorular aynı önbellek
    # kaydını paylaşsın. Mesafe hatası en çok ~80 m — "yakınımda" listesi için önemsiz.
    rows = await _get(client, f"{_BASE}/businesses/nearby", {
        "lat": round(lat, 3), "lng": round(lng, 3), "radius_m": radius_m, "limit": limit,
    })
    for r in rows:
        # TAM SAYI metre: mobil ChatBotItem.distance_m ilk sürümden beri Int; ondalıklı değer
        # (185.68) Gson'da NumberFormatException → kullanıcı "bağlantı koptu" görüyordu.
        m = r.pop("mesafe_m", None)
        r["distance_m"] = round(m) if m is not None else None
    return rows


# ---------------------------------------------------------------------------
# Coğrafi referans (81 il + ilçeler) — business servisinin PUBLIC /geo/* uçları.
# İnternal token GEREKMEZ (statik referans veri, zaten herkese açık).
# ---------------------------------------------------------------------------
async def all_cities(client: httpx.AsyncClient) -> list[dict]:
    resp = await client.get("/geo/cities")
    resp.raise_for_status()
    return resp.json()


async def districts_of_city(client: httpx.AsyncClient, plate: str) -> list[dict]:
    resp = await client.get("/geo/districts", params={"plate": plate})
    resp.raise_for_status()
    return resp.json()


async def city_by_name(client: httpx.AsyncClient, name: str) -> "dict | None":
    """"Ankara" → {"plate": "06", ...}. LLM plaka bilmez, şehir adı söyler.

    /geo/cities isme göre filtre KABUL ETMEZ (yalnızca tam liste, 7 gün cache'li) —
    81 satır ucuz olduğu için eşleşme burada, istemci tarafında yapılıyor."""
    kayitlar = await all_cities(client)
    hedef = name.strip().lower()
    for k in kayitlar:
        if k["city_name"].strip().lower() == hedef:
            return k
    return None


# ---------------------------------------------------------------------------
# Chef v2 eylemleri (chef-v2.md §22) — salt okunur; önbelleğe GİRMEZ (onbellek.py)
# ---------------------------------------------------------------------------
async def rezervasyon_uygun(client: httpx.AsyncClient, business_id, tarih, kisi: int) -> dict:
    """Herkese açık uygun-saat ucu (aynı hesap mobil rezervasyon ekranında da kullanılıyor)."""
    return await _get(client, f"/business-api/businesses/{business_id}/rezervasyon/uygun",
                      {"tarih": tarih.isoformat(), "kisi": kisi})


async def kullanici_rezervasyonlari(client: httpx.AsyncClient, user_id: str) -> list[dict]:
    return await _get(client, f"{_BASE}/users/{user_id}/rezervasyonlar")


async def kullanici_cekilis_ozeti(client: httpx.AsyncClient, user_id: str) -> dict:
    return await _get(client, f"{_BASE}/users/{user_id}/cekilis-ozeti")


async def yakin_firsatlar(client: httpx.AsyncClient, lat: float, lng: float) -> dict:
    return await _get(client, f"{_BASE}/firsatlar/yakinimda",
                      {"lat": round(lat, 3), "lng": round(lng, 3)})


async def isletme_chef_ozet(client: httpx.AsyncClient, business_id: str) -> dict:
    """İşletme Chef'i özeti (Faz 13.6) — önbelleğe girer (5 dk, sure()): veri haftalık."""
    return await _get(client, f"{_BASE}/businesses/{business_id}/chef-ozet")
