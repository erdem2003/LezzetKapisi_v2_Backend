"""
İşletme Chef'i (Faz 13.6 · hafiza/chef-v2.md §25) — işletme panelindeki Chef sekmesi.

Figma 22 haftalık özet · 23 puanım neden düştü · 24 kampanya öner · 25 rakiplerle karşılaştır ·
26 menüde ne iyi gidiyor · #28 haftalık aksiyon kartı.

YETKİ İKİ KATMAN: (1) yönlendirici bu araçları yalnız rol="business" iken bağlar, (2) her araç
rolü yeniden kontrol eder. İşletme kimliği = JWT sub (işletme hesaplarında sub = business_id);
model başka bir işletmenin verisini İSTEYEMEZ (parametre yok).

Kampanya da rezervasyon gibi TASLAK: işletme kartta onaylayınca mobil mevcut
`POST /business-api/campaigns` ucuna kendi JWT'siyle yayınlar.
"""

from datetime import datetime, timedelta, timezone

from langchain_core.tools import tool

from services.chatbot import db, kimlik
from services.chatbot.repository import business_repo, menu_repo
from services.chatbot.tools.common import bos, satirlar, yanit

_YETKISIZ = "Bu bilgi yalnız işletme hesabıyla görülebilir."


def _isletme() -> "str | None":
    return kimlik.kim() if kimlik.rol() == "business" else None


@tool
async def get_my_business_summary() -> dict:
    """İŞLETME SAHİBİ İÇİN: bu hafta vs geçen hafta (puan, oy, yorum), 4 haftalık şikâyet trendi,
    en çok artan şikâyet ve örnek yorum, 1 km içindeki rakipler ve bu haftanın yapılacakları.
    İşletme "haftam nasıl geçti", "puanım neden düştü", "rakiplerim", "ne yapmalıyım" dediğinde çağır."""
    bid = _isletme()
    if not bid:
        return bos("isletme_ozet", _YETKISIZ)
    ozet = await business_repo.isletme_chef_ozet(db.business_http(), bid)
    if ozet.get("bulunamadi"):
        return bos("isletme_ozet", "İşletme profili bulunamadı.")
    return yanit("isletme_ozet", [ozet])


@tool
async def get_my_menu_performance() -> dict:
    """İŞLETME SAHİBİ İÇİN: menüdeki en iyi giden 3 yemek ve en zayıf 3 yemek (en az 2 oy almış).
    İşletme "menüde ne iyi gidiyor", "hangi yemeğim beğenilmiyor" dediğinde çağır."""
    bid = _isletme()
    if not bid:
        return bos("menu_performans", _YETKISIZ)
    menu = await menu_repo.list_foods(db.menu_http(), siralama="puan", limit=40, business_ids=[bid])
    oylu = [y for y in menu if (y.get("count_star") or 0) >= 2]
    if not oylu:
        return bos("menu_performans", "Menüde henüz en az 2 oy almış yemek yok; yorum yapmak için erken.")
    sirali = sorted(oylu, key=lambda y: (y.get("average_star") or 0), reverse=True)
    iyi = [{**y, "grup": "yildiz"} for y in sirali[:3]]
    zayif = [{**y, "grup": "zayif"} for y in sirali[3:][-3:]]
    return yanit("menu_performans", satirlar(iyi + zayif))


@tool
async def draft_campaign(baslik: str, aciklama: str = "", gun: int = 3) -> dict:
    """İŞLETME SAHİBİ İÇİN: kampanya TASLAĞI hazırlar (yayınlamaz; işletme kartta onaylar).
    baslik 3-120 karakter (ör. "Hafta içi 15-17 arası çaya tatlı bizden"), aciklama en fazla 500,
    gun: kaç gün yayında kalsın (1-30). İşletme "kampanya öner/hazırla", "boş saatlerim için ne
    yapabilirim" dediğinde önce get_my_business_summary ile veriye bak, sonra çağır."""
    bid = _isletme()
    if not bid:
        return bos("kampanya_taslak", _YETKISIZ)
    baslik = (baslik or "").strip()[:120]
    if len(baslik) < 3:
        return bos("kampanya_taslak", "Kampanya başlığı en az 3 karakter olmalı.")
    bitis = datetime.now(timezone(timedelta(hours=3))) + timedelta(days=max(1, min(gun, 30)))
    return yanit("kampanya_taslak", [{"business_id": bid, "title": baslik,
                                      "body": (aciklama or "").strip()[:500] or None,
                                      "expires_at": bitis.replace(hour=23, minute=59, second=0, microsecond=0).isoformat()}])


ISLETME_TOOLS = [get_my_business_summary, get_my_menu_performance, draft_campaign]
