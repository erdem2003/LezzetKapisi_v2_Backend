"""
menu_db okuma katmanı — F3 (mimari denetim): artık burada SQL YOK.

ÖNCESİ: chatbot_ro ile menu_db'ye DOĞRUDAN bağlanıp ham SQL çalıştırıyordu —
database-per-service ihlaliydi. SONRASI: menu servisinin internal uçlarını
(`/menu-api/internal/...`) HTTP ile çağırıyor; TEK ESNEK SORGU deseni ve whitelist
menu servisine TAŞINDI (services/menu/repository/menu_repo.py:list_foods_internal vb.),
burada yalnızca çağrı + eski chatbot sıralama adlarının yeni ucun whitelist'ine
çevrilmesi var.

TOOL KATMANI HİÇBİR ŞEY FARK ETMEZ: fonksiyon adları/imzaları/dönüş şekli AYNI kaldı
(food_tools.py, business_tools.py, kisisel_tools.py, common.py tek satır değişmeden
çağırmaya devam eder) — yalnızca ilk parametre artık asyncpg pool değil, menu servisine
bağlı paylaşılan httpx.AsyncClient (bkz. services/chatbot/db.py:menu_http).

HATA YÖNETİMİ: business_repo.py ile AYNI gerekçe — `resp.raise_for_status()` yukarı
fırlar, routers/chatbot.py:send_prompt genel `except Exception` ile 502'ye çevirir.
"""

import asyncio
from uuid import UUID

import httpx

from shared.internal_token import internal_headers
from services.chatbot.repository.onbellek import onbellekli

_BASE = "/menu-api/internal"

# chatbot repo'sunun eski sıralama adları → menu servisinin internal uç whitelist'i
# (services/menu/routers/menu.py:_INTERNAL_FOOD_SORT_PATTERN). Modelden gelen bir metin
# hiçbir zaman doğrudan buraya girmiyor zaten (tool parametreleri sabit Literal/enum
# değil ama _liste çağıran her tool `siralama`yı kendi KODUNDA sabit geçiyor).
_SORT_MAP = {
    "ucuz": "cheapest",
    "pahali": "most_expensive",
    "puan": "top_rated",
    "fp": "best_fp",
    "yorum": "most_commented",
    "yeni": "new",
    "rastgele": "random",
}


async def _get(client: httpx.AsyncClient, path: str, params: "dict | None" = None):
    """İç uç çağrısı; sonuç kısa süre önbelleklenir (repository/onbellek.py)."""
    temiz = {k: v for k, v in (params or {}).items() if v is not None}

    async def cagir():
        resp = await client.get(path, params=temiz, headers=internal_headers())
        resp.raise_for_status()
        return resp.json()

    return await onbellekli(path, temiz, cagir)


async def all_categories(client: httpx.AsyncClient) -> list[dict]:
    return await _get(client, f"{_BASE}/categories")


async def category_by_name(client: httpx.AsyncClient, ad: str) -> "dict | None":
    """"pide" → {"food_id": 5, ...}. Kısmi eşleşme: model "pideler" diyebilir.

    Uç artık TÜM kısmi eşleşenleri (en KISA ad önce) liste olarak döner — ilk öğe eski
    `LIMIT 1` davranışının karşılığı."""
    rows = await _get(client, f"{_BASE}/categories", {"name": ad.strip()})
    if not rows:
        # Kategori kodları Türkçe harfsiz ("balik", "kofte"); kullanıcı "balık" yazar. Sadeleştirip
        # bir kez daha dene (telefon testi: "balık" kategori bulunamayıp ada düşüyordu).
        sade = ad.strip().casefold().translate(str.maketrans("ıişğüöç", "iisguoc")).replace("i̇", "i")
        if sade != ad.strip().casefold():
            rows = await _get(client, f"{_BASE}/categories", {"name": sade})
    return rows[0] if rows else None


async def list_foods(
    client: httpx.AsyncClient,
    *,
    siralama: str = "puan",
    limit: int = 5,
    category_id: "int | None" = None,
    business_ids: "list[UUID] | None" = None,
    min_price: "float | None" = None,
    max_price: "float | None" = None,
    text: "str | None" = None,
    min_votes: int = 0,
) -> list[dict]:
    """Filtrelenmiş + sıralanmış yemek listesi. Tüm yemek tool'ları bunu kullanır.

    min_votes: YENİ internal uçta YOK (faz1-2 whitelist'ine bilerek eklenmedi) — burada
    sessizce yok sayılır. Pratik etkisi yok: hiç oyu olmayan bir öğe zaten
    average_star/average_price_performance=0 ile döner ve DESC sıralamada en sona
    düşer; yalnızca sonuç KÜMESİNDEN çıkarılmıyor (bir slot işgal edebilir).

    business_ids BİRDEN FAZLA verilirse: uç TEK `business_id` kabul ediyor (faz1-2
    tasarımı, SQL'deki ANY() esnekliği HTTP'ye taşınmadı) — burada işletme başına
    PARALEL istek atılıp art arda eklenip `limit`'e kırpılıyor. Yeniden GLOBAL sıralama
    yapılmıyor: uç `created_at`'i döndürmediği için "yeni" sıralamasını merge sonrası
    tekrar üretemeyiz; her alt-liste zaten kendi işletmesi içinde doğru sırada geliyor.
    Pratikte business_ids çoğunlukla tek işletme (ör. "Aspava'nın menüsü").
    """
    from services.chatbot import kimlik
    if (ust := kimlik.butce()) is not None:     # #33 bütçe modu: zorunlu üst fiyat
        max_price = ust if max_price is None else min(max_price, ust)
        if min_price is not None and min_price > ust:
            return []
    sort = _SORT_MAP.get(siralama, "top_rated")
    ortak = {
        "sort": sort, "category_id": category_id,
        "min_price": min_price, "max_price": max_price, "text": text,
    }

    if not business_ids:
        return await _get(client, f"{_BASE}/foods", {**ortak, "limit": limit})
    if len(business_ids) == 1:
        return await _get(client, f"{_BASE}/foods",
                          {**ortak, "business_id": str(business_ids[0]), "limit": limit})

    sonuclar = await asyncio.gather(*(
        _get(client, f"{_BASE}/foods", {**ortak, "business_id": str(bid), "limit": limit})
        for bid in business_ids
    ))
    birlesik = [satir for parca in sonuclar for satir in parca]
    return birlesik[:limit]


async def foods_by_ids(client: httpx.AsyncClient, menu_ids: list[UUID]) -> list[dict]:
    """Karşılaştırma için: verilen menü id'lerinin tamamını getirir."""
    if not menu_ids:
        return []
    return await _get(client, f"{_BASE}/foods", {
        "ids": ",".join(str(i) for i in menu_ids), "limit": len(menu_ids),
    })


async def business_ids_by_category(client: httpx.AsyncClient, category_id: int, limit: int = 100) -> list[str]:
    """Bir kategoride yemeği OLAN işletmelerin id'leri.

    "Ankara'da pizzacılar" sorusunun ilk adımı: işletmelerin kategorisi YOKTUR,
    kategori menüdeki yemektedir — önce menu servisinden id'ler toplanır, sonra
    business_repo.list_businesses ile detaylar çekilir (iki servise dokunan tek akış)."""
    return await _get(client, f"{_BASE}/categories/{category_id}/business-ids", {"limit": limit})


# --- #14: kişiselleştirme (SALT OKUMA) --------------------------------------
async def user_taste_profile(client: httpx.AsyncClient, user_id: str) -> dict:
    """Kullanıcının damak profili: beğendiği kategoriler + ortalama verdiği puan."""
    return await _get(client, f"{_BASE}/users/{user_id}/taste-profile")


async def user_tried_foods(client: httpx.AsyncClient, user_id: str, limit: int = 10) -> list[dict]:
    """Kullanıcının puanladığı yemekler (en yüksek puandan başlayarak)."""
    return await _get(client, f"{_BASE}/users/{user_id}/tried-foods", {"limit": limit})


async def user_recommendations(client: httpx.AsyncClient, user_id: str, limit: int = 5) -> list[dict]:
    """Beğenilen kategorilerde henüz denenmemiş yüksek puanlı yemekler (#37'nin chatbot
    karşılığı — menu servisindeki AYNI repository fonksiyonu kullanılıyor, ayrı sorgu YOK)."""
    return await _get(client, f"{_BASE}/users/{user_id}/recommendations", {"limit": limit})
