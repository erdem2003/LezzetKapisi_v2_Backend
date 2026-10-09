"""
Chef v2 akşam planı (Figma 12, Faz 13.5) — "yemek → tatlı" rotası.

Yakındaki (3 km) işletmelerin menülerinden en yüksek puanlı ANA YEMEK ve TATLI seçilir, mümkünse
iki FARKLI işletmeden (rota hissi). Kategori kodları YOLO/food_categories seed'iyle hizalı:
11 künefe · 20 şekerpare · 21 tulumba tatlısı = tatlı. Figma'daki üçüncü durak "çay" için veri
yok (kafe kategorisi yok); uydurmamak için plan iki duraklı, not olarak söylenir.
"""

import asyncio

from langchain_core.tools import tool

from services.chatbot import db
from services.chatbot.repository import business_repo, menu_repo
from services.chatbot.tools.common import bos, satirlar, yanit

TATLI_KATEGORILERI = {11, 20, 21}
YARICAP_M = 3000


@tool
async def get_evening_plan(lat: float, lng: float) -> dict:
    """Kullanıcının yakınında akşam planı kurar: önce ana yemek, sonra tatlı için iki durak
    (mümkünse farklı iki işletme), mesafeleriyle.
    Kullanıcı "akşam planı yap", "yemekten sonra tatlı nerede", "bu akşam nereye gidelim, rota çıkar"
    dediğinde çağır. lat/lng bağlamdaki KULLANICININ KONUMU'ndan gelir; konum yoksa çağırma."""
    yakin = await business_repo.nearby(db.business_http(), lat, lng, YARICAP_M, 10)
    if not yakin:
        return bos("aksam_plani", "3 km içinde işletme bulunamadı.")
    # Şu an AÇIK olanlar öncelikli (telefon testi: plan kapalı bir yeri öneriyordu). Hiç açık yer
    # yoksa (saat bilgisi girilmemiş işletmeler dahil) hepsiyle devam edilir; kart "kapalı" yazar.
    acik = [b for b in yakin if b.get("open_now")]
    yakin = acik or [b for b in yakin if b.get("open_now") is not False] or yakin
    mesafe = {str(b["business_id"]): b for b in yakin}
    menuler = await asyncio.gather(*(
        menu_repo.list_foods(db.menu_http(), siralama="puan", limit=8, business_ids=[b["business_id"]])
        for b in yakin
    ))
    yemekler = [y for parca in menuler for y in parca if y.get("active", True)]
    tatlilar = [y for y in yemekler if TATLI_KATEGORILERI & set(y.get("category_ids") or [])]
    analar = [y for y in yemekler if y not in tatlilar]
    def puan(y):
        return (y.get("average_star") or 0, y.get("count_star") or 0)
    if not analar:
        return bos("aksam_plani", "Yakındaki menülerde ana yemek bulunamadı.")
    ana = max(analar, key=puan)
    tatli_aday = sorted(tatlilar, key=puan, reverse=True)
    tatli = next((t for t in tatli_aday if t["business_id"] != ana["business_id"]), tatli_aday[0] if tatli_aday else None)
    duraklar = []
    for sira, (rol, y) in enumerate((("yemek", ana), ("tatli", tatli)), 1):
        if y is None:
            continue
        b = mesafe.get(str(y["business_id"]), {})
        duraklar.append({**y, "sira": sira, "rol": rol, "business_name": b.get("business_name"),
                         "distance_m": b.get("distance_m"), "open_now": b.get("open_now")})
    not_ = None if tatli else "Yakında tatlı menüsü olan yer yok; plan tek duraklı."
    return yanit("aksam_plani", satirlar(duraklar), **({"note": not_} if not_ else {}))


PLAN_TOOLS = [get_evening_plan]
