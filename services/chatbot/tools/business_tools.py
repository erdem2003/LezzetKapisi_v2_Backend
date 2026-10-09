"""
İşletme tool'ları — business_db üzerinde salt okunur.

ŞEHİR ADI vs PLAKA: veritabanı şehri plaka kodu olarak tutar ("06"), model ise
"Ankara" der. Plakayı modele sordurmak yerine tool'lar şehir ADINI alıp plakayı
kendi içinde çözer (`_plaka`). Model tarafında bir bilgi gereksinimi eksilir.

v1'de her sıralamanın `_by_city` varyantı ayrı tool'du; burada `city` parametre.
"""

from uuid import UUID

from langchain_core.tools import tool

from services.chatbot import db
from services.chatbot.repository import business_repo, menu_repo
from services.chatbot.tools.common import (
    isletme_idleri,
    LABEL_NAMES,
    bos,
    etiketleri_adlandir,
    limitle,
    satirlar,
    yanit,
)

ASGARI_OY = 1


def _uuidler(degerler: "list[str] | None") -> list[UUID]:
    cikti = []
    for d in degerler or []:
        try:
            cikti.append(UUID(str(d)))
        except (ValueError, AttributeError, TypeError):
            continue
    return cikti


async def _plaka(sehir: str) -> "str | None":
    """"Ankara" → "06". Zaten plaka verilmişse olduğu gibi döner."""
    if not sehir:
        return None
    s = sehir.strip()
    if s.isdigit():
        return s.zfill(2)
    kayit = await business_repo.city_by_name(db.business_http(), s)
    return kayit["plate"] if kayit else None


def _isletmeler(rows: list[dict], tip: str = "business_list") -> dict:
    if not rows:
        return bos(tip, "Bu kriterlere uyan işletme bulunamadı.")
    return yanit(tip, [etiketleri_adlandir(b) for b in satirlar(rows)])


async def _liste(sehir: str, tip: str = "business_list", **filtreler) -> dict:
    """Şehir adını plakaya çevirip listeler. Şehir bulunamazsa açıklama döner."""
    plaka = None
    if sehir:
        plaka = await _plaka(sehir)
        if not plaka:
            return bos(tip, f"'{sehir}' diye bir şehir bulunamadı.")
    rows = await business_repo.list_businesses(db.business_http(), plate=plaka, **filtreler)
    return _isletmeler(rows, tip)


# ---------------------------------------------------------------------------
# Kimlik / arama
# ---------------------------------------------------------------------------
@tool
async def get_business_id_by_name(names: list[str]) -> dict:
    """İşletme ADLARINDAN id'lerini bulur. Birden çok adı TEK çağrıda ver.

    Karşılaştırma akışının İLK adımıdır.
    Örnek: get_business_id_by_name(names=["Aspava", "Burger King"])
    Tam ad eşleşmesi arar; bulunamazsa search_businesses_by_name dene.
    """
    rows = await business_repo.find_by_names(db.business_http(), names)
    if not rows:
        return bos("business_list", f"Şu adlarla işletme bulunamadı: {', '.join(names or [])}")
    return _isletmeler(rows)


@tool
async def search_businesses_by_name(text: str, k: int = 5) -> dict:
    """Adında geçen metne göre işletme arar (kısmi eşleşme).

    Tam ad bilinmiyorsa bunu kullan. Örnek: "aspava diye bir yer var mı".
    """
    rows = await business_repo.list_businesses(
        db.business_http(), siralama="puan", text=text, limit=limitle(k)
    )
    return _isletmeler(rows)


@tool
async def get_businesses_by_id(business_ids: list[str]) -> dict:
    """Verilen id'lerin işletme detaylarını getirir.

    YALNIZCA kullanıcı tek bir işletmenin detayını istediğinde çağır.
    Karşılaştırma akışında bunu ÇAĞIRMA — orada compare_businesses son adımdır.
    """
    ids = _uuidler(business_ids)
    if not ids:
        return bos("business_list", "Geçerli işletme id'si verilmedi.")
    return _isletmeler(await business_repo.by_ids(db.business_http(), ids))


# ---------------------------------------------------------------------------
# Listeler / sıralamalar — hepsinde `city` İSTEĞE BAĞLI ("" = tüm ülke)
# ---------------------------------------------------------------------------
@tool
async def get_businesses_by_city(city: str, k: int = 5) -> dict:
    """Bir şehirdeki işletmeleri puana göre sıralı listeler.

    city ŞEHİR ADIDIR ("Ankara", "İstanbul") — plaka kodu bilmene gerek yok.
    """
    return await _liste(city, siralama="puan", limit=limitle(k))


@tool
async def get_top_rated_businesses(city: str = "", k: int = 5) -> dict:
    """En yüksek PUANLI işletmeleri listeler (yıldız ortalaması).

    city verilirse yalnızca o şehirden seçer (boş = tüm ülke).
    Örnek: "Ankara'nın en iyi yerleri", "en beğenilen işletmeler".
    """
    return await _liste(city, siralama="puan", min_votes=ASGARI_OY, limit=limitle(k))


@tool
async def get_most_starred_businesses(city: str = "", k: int = 5) -> dict:
    """En çok OY ALAN işletmeleri listeler (oy SAYISI, ortalama değil).

    get_top_rated_businesses ile FARKI: orası "puanı en yüksek", burası "en çok
    kişinin oyladığı" — yani en tanınan/en çok ilgi gören yerler.
    """
    return await _liste(city, siralama="oy", limit=limitle(k))


@tool
async def get_most_commented_businesses(city: str = "", k: int = 5) -> dict:
    """En çok YORUM almış işletmeleri listeler (popülerlik göstergesi)."""
    return await _liste(city, siralama="yorum", limit=limitle(k))


@tool
async def get_new_businesses(city: str = "", k: int = 5) -> dict:
    """Platforma EN SON katılan işletmeleri listeler.

    Örnek: "yeni açılan yerler", "yeni eklenen işletmeler".
    """
    return await _liste(city, siralama="yeni", limit=limitle(k))


@tool
async def get_random_businesses(city: str = "", k: int = 3) -> dict:
    """RASTGELE işletme önerir (her çağrıda farklı sonuç).

    Örnek: "nereye gitsem bilmiyorum", "bana bir yer öner".
    """
    return await _liste(city, siralama="rastgele", limit=limitle(k))


@tool
async def get_businesses_by_category(category_id: int, city: str = "", k: int = 5) -> dict:
    """Belirli bir KATEGORİDE yemeği olan işletmeleri listeler.

    Örnek: "Ankara'da pizzacılar", "döner yapan yerler".
    category_id'yi önce get_category_id_by_name ile al. city boş = tüm ülke.

    NOT: işletmelerin kendi kategorisi yoktur; kategori menüdeki yemektedir.
    Bu tool önce o kategoride yemeği olan işletmeleri bulur, sonra detaylarını getirir.
    """
    ids = await menu_repo.business_ids_by_category(db.menu_http(), category_id)
    if not ids:
        return bos("business_list", "Bu kategoride yemeği olan işletme bulunamadı.")

    plaka = None
    if city:
        plaka = await _plaka(city)
        if not plaka:
            return bos("business_list", f"'{city}' diye bir şehir bulunamadı.")

    rows = await business_repo.list_businesses(
        db.business_http(), siralama="puan", ids=_uuidler(ids), plate=plaka, limit=limitle(k),
    )
    if not rows:
        return bos("business_list",
                   f"{city or 'Bu bölgede'} bu kategoride işletme bulunamadı.")
    return _isletmeler(rows)


@tool
async def compare_businesses(business_ids: list[str] = None, business_names: list[str] = None) -> dict:
    """İki veya daha fazla işletmeyi yan yana karşılaştırır.

    İşletme ADLARINI biliyorsan doğrudan business_names ver (tek adım; get_business_id_by_name
    GEREKMEZ). KARŞILAŞTIRMA AKIŞININ SON ADIMIDIR: bu tool'dan sonra BAŞKA tool çağırma.
    Örnek: "Kordon Lezzet ile Konya Sofrası'nı karşılaştır" →
    business_names=["Kordon Lezzet", "Konya Sofrası"].
    """
    ids = await isletme_idleri(business_ids, business_names)
    if len(ids) < 2:
        return bos("comparison_business", "Karşılaştırma için en az iki geçerli işletme id'si gerekli.")
    rows = await business_repo.by_ids(db.business_http(), ids)
    return _isletmeler(rows, tip="comparison_business")


@tool
async def get_business_labels(business_ids: list[str] = None, business_names: list[str] = None) -> dict:
    """Bir işletmenin yorumlarından çıkarılan ŞİKÂYET/ÖVGÜ sayaçlarını getirir.

    Etiketler yapay zekânın (BERT) yorumlardan çıkardığı sayılardır:
    hijyen, kurye, kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi,
    genel_olumlu, belirsiz. Sayı ne kadar yüksekse o konuda o kadar çok yorum var.

    İşletme ADINI biliyorsan business_names ver (id gerekmez).
    Örnek: "bu yerin hijyeni nasıl", "porsiyonları küçük mü", "şikâyet var mı".
    """
    ids = await isletme_idleri(business_ids, business_names)
    if not ids:
        return bos("business_list", "Geçerli işletme id'si verilmedi.")
    rows = await business_repo.by_ids(db.business_http(), ids)
    if not rows:
        return bos("business_list", "İşletme bulunamadı.")

    sade = []
    for b in satirlar(rows):
        b = etiketleri_adlandir(b)
        sade.append({
            "business_id": b["business_id"],
            "business_name": b["business_name"],
            "count_comments": b["count_comments"],
            "labels": b["labels"],
        })
    return yanit("business_list", sade, label_names=LABEL_NAMES)


BUSINESS_TOOLS = [
    get_business_id_by_name,
    search_businesses_by_name,
    get_businesses_by_id,
    get_businesses_by_city,
    get_businesses_by_category,
    get_top_rated_businesses,
    get_most_starred_businesses,
    get_most_commented_businesses,
    get_new_businesses,
    get_random_businesses,
    compare_businesses,
    get_business_labels,
]
