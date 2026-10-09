"""
Chatbot — dış bağımlılıklar.

F3 ÖNCESİ: chatbot_ro ile menu_db + business_db'ye İKİ salt okunur havuz açıyordu ve
repository katmanı doğrudan SQL çalıştırıyordu — database-per-service ihlaliydi.

F3'TE (mimari denetim): repository katmanı business/menu servislerinin internal
uçlarını HTTP ile çağıracak şekilde yeniden yazıldı; DB havuzları geçici olarak
duruyordu (yalnızca tests/conftest.py'nin fixture'ları için).

F4'TE: eski Postgres havuzları (`init_pools`/`close_pools`/`menu_pool`/`business_pool`)
ve `chatbot_ro` rolü tamamen kaldırıldı — chatbot artık Postgres'e HİÇ bağlanmıyor,
veriye yalnızca aşağıdaki paylaşılan HTTP istemcileriyle ulaşıyor.

NEDEN İSTEK BAŞINA YENİ istemci DEĞİL, TEK PAYLAŞILAN AsyncClient: business/menu
router'larındaki `async with httpx.AsyncClient(...)` deseni İSTEK BAŞINA bir bağlantı
kurup kapatıyor — orada bu, o router ucu için saniyede birkaç çağrı demek. Chatbot'ta
TEK bir sohbet turu bile beş-altı tool çağrısı üretebiliyor (ör. karşılaştırma akışı);
her birinde yeni TCP/TLS el sıkışması kurmak yerine connection pool'lu TEK istemci
paylaşılıyor — `cekilis_worker.tick(r, client)`'in "bağlantı ömrü uygulama ömrüyle
eşleşsin" gerekçesinin aynısı.

`menu_http()`/`business_http()` fonksiyon olarak dışa açılıyor (değişken DEĞİL) ki
testler (`tests/conftest.py:chatbot_client`) bunları monkeypatch'leyip gerçek ağ
yerine business_client/menu_client'ın ASGITransport'una yönlendirebilsin.
"""

import httpx

from services.chatbot.config import settings

_HTTP_TIMEOUT = 10  # saniye

_menu_http: "httpx.AsyncClient | None" = None
_business_http: "httpx.AsyncClient | None" = None
_user_http: "httpx.AsyncClient | None" = None


async def init_pools() -> None:
    """Uygulama açılışında (lifespan) internal HTTP istemcilerini açar.

    Ad hâlâ `init_pools` (çoğul) — DB havuzları gitti ama main.py/tests bu adı
    çağırıyor; anlamsız bir yeniden adlandırma için diff büyütmeye değmedi.
    """
    global _menu_http, _business_http, _user_http
    _menu_http = httpx.AsyncClient(base_url=settings.menu_service_url, timeout=_HTTP_TIMEOUT)
    _business_http = httpx.AsyncClient(base_url=settings.business_service_url, timeout=_HTTP_TIMEOUT)
    # Hafıza best-effort: kısa zaman aşımı, user servisi yavaşsa Chef beklemesin.
    _user_http = httpx.AsyncClient(base_url=settings.user_service_url, timeout=3)


async def close_pools() -> None:
    if _menu_http is not None:
        await _menu_http.aclose()
    if _business_http is not None:
        await _business_http.aclose()
    if _user_http is not None:
        await _user_http.aclose()


def menu_http() -> httpx.AsyncClient:
    """Menu servisinin internal uçlarına giden PAYLAŞILAN istemci (base_url = ayarlanmış
    MENU_SERVICE_URL) — repository fonksiyonları buradan sonra SADECE göreli yol verir."""
    return _menu_http


def user_http() -> "httpx.AsyncClient | None":
    """User servisinin Chef hafıza iç uçları (Defter + sohbet geçmişi)."""
    return _user_http


def business_http() -> httpx.AsyncClient:
    """Business servisinin internal uçlarına (+ public /geo/*) giden PAYLAŞILAN istemci."""
    return _business_http


async def ping() -> bool:
    """/ready için: business/menu servislerinin internal sağlık uçları cevap veriyor mu?"""
    try:
        r1 = await _business_http.get("/health")
        r2 = await _menu_http.get("/health")
        return r1.status_code < 500 and r2.status_code < 500
    except httpx.HTTPError:
        return False
