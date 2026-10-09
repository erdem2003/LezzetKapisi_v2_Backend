"""
Yemek (menü) tool'ları — menu_db üzerinde salt okunur.

Tool açıklamaları (docstring) MODELE GİDER: tool seçimini onlar belirler.
Kısa, ayırt edici ve Türkçe örnekli yazıldı.

v1 KARŞILAŞTIRMASI:
  v1'de her sıralamanın `_by_business` ve `_by_category` varyantı ayrı tool'du
  (7 sıralama × 3 filtre ≈ 21 tool). Burada filtreler PARAMETRE: aynı yetenekler,
  11 tool. Model "en yüksek puanlı pide" için ayrı bir tool aramaz,
  get_top_rated_foods(category_id=...) çağırır.
"""

from uuid import UUID

from langchain_core.tools import tool

from services.chatbot import db
from services.chatbot.repository import menu_repo
from services.chatbot.tools.common import (
    isletme_idleri,
    bos,
    isletme_adlarini_ekle,
    limitle,
    satirlar,
    yanit,
)

# Sıralamalarda "tek oyla zirve" olmasın diye asgari oy şartı.
ASGARI_OY = 1


def _uuidler(degerler: "list[str] | None") -> "list[UUID] | None":
    """Metin id'leri UUID'ye çevirir; bozuk olanları sessizce atar.

    Model bazen uydurma id üretir; sorgu patlamamalı, boş dönmeli.
    """
    if not degerler:
        return None
    cikti = []
    for d in degerler:
        try:
            cikti.append(UUID(str(d)))
        except (ValueError, AttributeError, TypeError):
            continue
    return cikti or None


async def _liste(tip: str = "food_list", **filtreler) -> dict:
    rows = await menu_repo.list_foods(db.menu_http(), **filtreler)
    if not rows:
        return bos(tip, "Bu kriterlere uyan yemek bulunamadı.")
    return yanit(tip, await isletme_adlarini_ekle(satirlar(rows)))


# ---------------------------------------------------------------------------
# Kategoriler
# ---------------------------------------------------------------------------
@tool
async def get_all_food_categories() -> dict:
    """Sistemdeki tüm yemek kategorilerini (döner, pide, köfte...) id'leriyle listeler.

    Kullanıcı "hangi kategoriler var" diye sorduğunda çağır. Tek bir kategorinin
    id'si lazımsa get_category_id_by_name daha hızlıdır.
    """
    rows = await menu_repo.all_categories(db.menu_http())
    if not rows:
        return bos("category_list", "Kategori listesi boş.")
    return yanit("category_list", satirlar(rows))


@tool
async def get_category_id_by_name(name: str) -> dict:
    """Kategori ADINDAN id'sini bulur ("pide" → 5).

    Kategori filtresi olan tool'lara (get_top_rated_foods, get_cheapest_foods ...)
    category_id vermeden önce bunu çağır. Kısmi eşleşme yeterlidir.
    """
    kayit = await menu_repo.category_by_name(db.menu_http(), name)
    if kayit:
        return yanit("category_list", [kayit])
    # Kategori yok ("kebap" bir kategori değil; iskender/köfte var): YEMEK ADINDA ara ve gerçek
    # veriyi dön. Önceden yalnız "bulunamadı" dönüyordu ve model boşluğu uyduruyordu
    # ("Zaniolo'da beğenilen kebap çeşitleri var" — telefonda yakalandı, 2026-10-09).
    adlar = await _liste(siralama="puan", text=name, limit=limitle(5))
    if adlar.get("data"):
        adlar["note"] = (f"'{name}' bir kategori değil; adında '{name}' geçen yemekler bunlar. "
                         "Bunları kategori filtresi gibi kullanma, doğrudan bunlarla cevap ver.")
        return adlar
    return bos("food_list", f"'{name}' adında ne kategori ne yemek var. Kullanıcıya bulunmadığını "
                            "söyle; işletme ya da yemek UYDURMA.")


# ---------------------------------------------------------------------------
# Yemek listeleri — hepsinde category_id ve business_ids İSTEĞE BAĞLI filtre
# ---------------------------------------------------------------------------
@tool
async def get_foods_by_category(category_id: int, k: int = 5) -> dict:
    """Belirli bir kategorideki yemekleri puana göre sıralı getirir.

    category_id'yi bilmiyorsan önce get_category_id_by_name çağır.
    """
    return await _liste(siralama="puan", category_id=category_id, limit=limitle(k))


@tool
async def get_foods_by_price_range(
    min_price: float, max_price: float, category_id: int = 0,
    business_ids: list[str] = None, business_names: list[str] = None, k: int = 5,
) -> dict:
    """Fiyat ARALIĞINDAKİ ya da bir fiyatın ALTINDAKİ/ÜSTÜNDEKİ yemekleri ucuzdan pahalıya listeler.

    Kullanıcı bir fiyat sınırı söylediğinde ("100 ile 200 TL arası", "150 TL altı",
    "300 liraya kadar") HER ZAMAN bunu çağır; get_cheapest_foods sınır uygulamaz.
    Yalnız üst sınır varsa min_price=0, yalnız alt sınır varsa max_price=100000 ver.
    category_id (0 = filtre yok), business_ids ya da business_names (işletme ADI) ile daraltılabilir.
    Örnek: "100-200 TL arası pide", "Aspava'da 150 TL altı ne var".
    """
    return await _liste(
        siralama="ucuz", min_price=min_price, max_price=max_price,
        category_id=category_id or None, business_ids=(await isletme_idleri(business_ids, business_names)) or None,
        limit=limitle(k),
    )


@tool
async def get_cheapest_foods(
    category_id: int = 0, business_ids: list[str] = None, business_names: list[str] = None,
    k: int = 5,
) -> dict:
    """En UCUZ yemekleri listeler (fiyat sınırı UYGULAMAZ).

    Kullanıcı bir fiyat aralığı ya da sınırı söylediyse bunu DEĞİL get_foods_by_price_range'i çağır.
    business_ids ya da business_names (işletme ADI; id gerekmez) verilirse yalnızca o
    işletmelerden seçer. Örnek: "Konya Sofrası'nın en ucuzu" → business_names=["Konya Sofrası"].
    category_id verilirse yalnızca o kategoriden.
    """
    return await _liste(
        siralama="ucuz", category_id=category_id or None,
        business_ids=(await isletme_idleri(business_ids, business_names)) or None, limit=limitle(k),
    )


@tool
async def get_most_expensive_foods(
    category_id: int = 0, business_ids: list[str] = None, k: int = 5,
) -> dict:
    """En PAHALI yemekleri listeler.

    Örnek: "en pahalı yemek ne", "bu işletmenin en pahalı ürünü".
    """
    return await _liste(
        siralama="pahali", category_id=category_id or None,
        business_ids=_uuidler(business_ids), limit=limitle(k),
    )


@tool
async def get_top_rated_foods(
    category_id: int = 0, business_ids: list[str] = None, k: int = 5,
) -> dict:
    """En yüksek YILDIZ ortalamasına sahip yemekleri listeler.

    Hiç oy almamış yemekler elenir (tek oyla 5 yıldız "en iyi" sayılmaz).
    Örnek: "en beğenilen yemekler", "Aspava'nın en iyi yemeği" (business_ids ile).
    """
    return await _liste(
        siralama="puan", category_id=category_id or None,
        business_ids=_uuidler(business_ids), min_votes=ASGARI_OY, limit=limitle(k),
    )


@tool
async def get_best_price_performance_foods(
    category_id: int = 0, business_ids: list[str] = None, k: int = 5,
) -> dict:
    """Fiyat/performansı en yüksek yemekleri listeler (0-10 puan).

    "En ucuz" ile KARIŞTIRMA: bu, parasının karşılığını en iyi veren yemektir.
    Örnek: "fiyatına göre en iyi yemek hangisi".
    """
    return await _liste(
        siralama="fp", category_id=category_id or None,
        business_ids=_uuidler(business_ids), min_votes=ASGARI_OY, limit=limitle(k),
    )


@tool
async def get_most_commented_foods(
    category_id: int = 0, business_ids: list[str] = None, k: int = 5,
) -> dict:
    """En çok YORUM almış yemekleri listeler (popülerlik göstergesi)."""
    return await _liste(
        siralama="yorum", category_id=category_id or None,
        business_ids=_uuidler(business_ids), limit=limitle(k),
    )


@tool
async def get_new_foods(
    category_id: int = 0, business_ids: list[str] = None, k: int = 5,
) -> dict:
    """Menüye EN SON eklenen yemekleri listeler.

    Örnek: "yeni ne var", "bu hafta eklenenler", "yeni çıkan tatlılar".
    """
    return await _liste(
        siralama="yeni", category_id=category_id or None,
        business_ids=_uuidler(business_ids), limit=limitle(k),
    )


@tool
async def get_random_foods(category_id: int = 0, k: int = 3) -> dict:
    """RASTGELE yemek önerir (her çağrıda farklı sonuç).

    Örnek: "ne yesem bilmiyorum", "bana bir şey öner", "sürpriz yap".
    """
    return await _liste(
        siralama="rastgele", category_id=category_id or None, limit=limitle(k),
    )


@tool
async def get_foods_by_business(
    business_ids: list[str] = None, business_names: list[str] = None,
    category_id: int = 0, k: int = 10,
) -> dict:
    """Verilen işletmelerin menüsündeki yemekleri getirir (puana göre sıralı).

    İşletmenin ADINI biliyorsan doğrudan business_names ver (get_business_id_by_name
    çağırmana GEREK YOK); id'si zaten elindeyse business_ids ver.
    Örnek: "Aspava'nın menüsünde ne var" → business_names=["Aspava"].
    """
    ids = await isletme_idleri(business_ids, business_names)
    if not ids:
        return bos("food_list", "Geçerli işletme id'si verilmedi.")
    return await _liste(
        siralama="puan", business_ids=ids, category_id=category_id or None, limit=limitle(k),
    )


@tool
async def search_foods_by_name(text: str, k: int = 5) -> dict:
    """Adında geçen metne göre yemek arar.

    Örnek: "adana kebap var mı", "lahmacun bulabilir misin".
    """
    return await _liste(siralama="puan", text=text, limit=limitle(k))


@tool
async def compare_foods(menu_ids: list[str]) -> dict:
    """İki veya daha fazla yemeği yan yana karşılaştırır.

    KARŞILAŞTIRMA AKIŞININ SON ADIMIDIR. Önce ilgili yemekleri bulan bir tool
    çağır, dönen kayıtlardaki menu_id'leri buraya ver. Bu tool'dan sonra
    BAŞKA tool çağırma.
    """
    ids = _uuidler(menu_ids) or []
    if len(ids) < 2:
        return bos("comparison_food", "Karşılaştırma için en az iki geçerli yemek id'si gerekli.")
    rows = await menu_repo.foods_by_ids(db.menu_http(), ids)
    if not rows:
        return bos("comparison_food", "Verilen id'lerle yemek bulunamadı.")
    return yanit("comparison_food", await isletme_adlarini_ekle(satirlar(rows)))


FOOD_TOOLS = [
    get_all_food_categories,
    get_category_id_by_name,
    get_foods_by_category,
    get_foods_by_price_range,
    get_cheapest_foods,
    get_most_expensive_foods,
    get_top_rated_foods,
    get_best_price_performance_foods,
    get_most_commented_foods,
    get_new_foods,
    get_random_foods,
    get_foods_by_business,
    search_foods_by_name,
    compare_foods,
]
