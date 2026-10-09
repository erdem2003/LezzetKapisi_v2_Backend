"""
Coğrafi tool'lar — il/ilçe listeleri ve KONUM tabanlı arama.

`get_nearby_businesses` v2'nin en önemli yeni yeteneği: v1 Firestore'da
coğrafi sorgu yoktu, chatbot "yakınımdaki" sorusunu hiç cevaplayamıyordu.
PostGIS ile artık yarıçap içi arama ve mesafeye göre sıralama yapılabiliyor.
"""

from langchain_core.tools import tool

from services.chatbot import db
from services.chatbot.repository import business_repo
from services.chatbot.tools.common import (
    bos,
    etiketleri_adlandir,
    limitle,
    satirlar,
    yanit,
)

VARSAYILAN_YARICAP_M = 5000    # 5 km — "yakınımda" için makul şehir içi mesafe
EN_FAZLA_YARICAP_M = 50000     # 50 km — üstü "yakın" sayılmaz


@tool
async def get_all_cities() -> dict:
    """Türkiye'deki 81 ili plaka koduyla listeler.

    Genellikle GEREKMEZ: şehir alan tool'lar şehir ADINI kabul eder ve plakayı
    kendileri çözer. Yalnızca kullanıcı "hangi şehirler var" diye sorarsa çağır.
    """
    rows = await business_repo.all_cities(db.business_http())
    return yanit("city_list", satirlar(rows))


@tool
async def get_districts_by_city(city: str) -> dict:
    """Bir ilin ilçelerini listeler. city şehir ADIDIR ("Ankara")."""
    s = city.strip()
    plaka = s.zfill(2) if s.isdigit() else None
    if plaka is None:
        kayit = await business_repo.city_by_name(db.business_http(), s)
        if not kayit:
            return bos("city_list", f"'{city}' diye bir şehir bulunamadı.")
        plaka = kayit["plate"]

    rows = await business_repo.districts_of_city(db.business_http(), plaka)
    if not rows:
        return bos("city_list", f"{city} için ilçe kaydı yok.")
    return yanit("city_list", satirlar(rows))


@tool
async def get_businesses_by_district(city: str, district: str, k: int = 5) -> dict:
    """Bir ilin belirli İLÇESİNDEKİ işletmeleri puana göre listeler.

    Örnek: "Çankaya'da nereye gidebilirim" → city="Ankara", district="Çankaya".
    Bilinen bir ilçe adıysa ili KENDİN çıkar ve SORMA (Çankaya → Ankara, Kadıköy → İstanbul,
    Bornova → İzmir). Yalnız aynı adlı ilçe birden çok ilde varsa ("Merkez") ili sor.
    """
    s = city.strip()
    plaka = s.zfill(2) if s.isdigit() else None
    if plaka is None:
        kayit = await business_repo.city_by_name(db.business_http(), s)
        if not kayit:
            return bos("business_list", f"'{city}' diye bir şehir bulunamadı.")
        plaka = kayit["plate"]

    rows = await business_repo.list_businesses(
        db.business_http(), siralama="puan", plate=plaka, district=district, limit=limitle(k)
    )
    if not rows:
        return bos("business_list", f"{city}/{district} bölgesinde işletme bulunamadı.")
    return yanit("business_list", [etiketleri_adlandir(b) for b in satirlar(rows)])


@tool
async def get_nearby_businesses(
    latitude: float, longitude: float, radius_m: int = 5000, k: int = 5
) -> dict:
    """Kullanıcının KONUMUNA en yakın işletmeleri mesafesiyle birlikte listeler.

    Sonuçlar yakından uzağa sıralıdır ve her kayıtta `distance_m` (metre) vardır.
    radius_m varsayılan 5000 (5 km), en fazla 50000.

    Örnek: "yakınımda nerede yemek yiyebilirim", "en yakın dönerci".
    Konum bilgisi isteğin kendisinden gelir; kullanıcıya enlem/boylam SORMA —
    konum yoksa bunun yerine şehir/ilçe tabanlı tool'ları kullan.
    """
    yaricap = max(100, min(int(radius_m or VARSAYILAN_YARICAP_M), EN_FAZLA_YARICAP_M))
    rows = await business_repo.nearby(db.business_http(), latitude, longitude, yaricap, limitle(k))
    if not rows:
        return bos("business_list", f"{yaricap} metre çevrede işletme bulunamadı.")
    return yanit("business_list", [etiketleri_adlandir(b) for b in satirlar(rows)],
                 radius_m=yaricap)


GEO_TOOLS = [
    get_all_cities,
    get_districts_by_city,
    get_businesses_by_district,
    get_nearby_businesses,
]
