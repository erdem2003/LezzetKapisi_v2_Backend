"""
Tool'ların paylaştığı yardımcılar.

ÜÇ İŞ YAPAR:
  1. Veritabanı satırlarını JSON'a çevirir (UUID/Decimal/datetime → str/sayı).
     Tool sonucu ToolMessage içinde JSON olarak modele gider; ham tipler serileşmez.
  2. Yemeklere İŞLETME ADINI ekler (cross-DB zenginleştirme).
  3. Ortak sözleşmeyi kurar: her tool {"type": ..., "data": [...]} döner.
     v1'deki bu sözleşme korundu çünkü MOBİL yanıt tipine göre farklı kart çiziyor
     (food_list, business_list, comparison_food ...). Tip adları değişirse mobil bozulur.
"""

from decimal import Decimal
from datetime import date, datetime
from uuid import UUID

from services.chatbot.config import settings
from services.chatbot import db
from services.chatbot.repository import business_repo

# business_stats.labels[8] — NLP Worker'ın doldurduğu sayaçların sırası.
# Modelin "hijyen şikâyeti çok" diyebilmesi için indeks→ad eşlemesi gerekli.
LABEL_NAMES = [
    "hijyen", "kurye", "kotu_lezzet", "porsiyon",
    "eksik_urun", "fiyat_problemi", "genel_olumlu", "belirsiz",
]


def _sade(deger):
    """Tek bir değeri JSON'a uygun hale getirir."""
    if isinstance(deger, UUID):
        return str(deger)
    if isinstance(deger, Decimal):
        return float(deger)
    if isinstance(deger, (datetime, date)):
        return deger.isoformat()
    if isinstance(deger, list):
        return [_sade(x) for x in deger]
    return deger


def satirlar(rows: list[dict]) -> list[dict]:
    """DB satırlarını JSON'a uygun sözlüklere çevirir."""
    return [{k: _sade(v) for k, v in r.items()} for r in rows]


def limitle(k: "int | None") -> int:
    """Modelin istediği kayıt sayısını makul sınırlar içine çeker.

    Model bazen k=100 ister; bu hem maliyeti hem de 'çok veri → kötü cevap'
    riskini büyütür. Üst sınır config'ten gelir.
    """
    if not k or k < 1:
        return settings.default_limit
    return min(k, settings.max_limit)


async def isletme_adlarini_ekle(foods: list[dict]) -> list[dict]:
    """Yemek kayıtlarına `business_name` ekler.

    menu_db yalnızca `business_id` tutar (database-per-service); ad business_db'de.
    Chatbot İKİ havuza da sahip olduğu için tek ek sorguyla birleştirebiliyor —
    read-model yaklaşımının pratik faydası tam olarak burası.
    """
    if not foods:
        return foods

    ids = list({f["business_id"] for f in foods if f.get("business_id")})
    if not ids:
        return foods

    kayitlar = await business_repo.by_ids(db.business_http(), [UUID(str(i)) for i in ids])
    ad = {str(b["business_id"]): b["business_name"] for b in kayitlar}

    for f in foods:
        f["business_name"] = ad.get(str(f.get("business_id")), "Bilinmeyen işletme")
    return foods


def etiketleri_adlandir(business: dict) -> dict:
    """labels[8] dizisini {"hijyen": 3, "porsiyon": 1, ...} sözlüğüne çevirir.

    Ham dizi modele bir şey ifade etmiyor; adlandırılmış hali "hijyen şikâyeti
    çok" gibi cümleler kurmasını sağlıyor. Sıfır olanlar atılır (bağlam küçülsün).
    """
    ham = business.get("labels") or []
    business["labels"] = {
        ad: int(ham[i]) for i, ad in enumerate(LABEL_NAMES) if i < len(ham) and ham[i]
    }
    return business


def yanit(tip: str, data: list[dict], **ek) -> dict:
    """Tool'ların ortak dönüş biçimi."""
    return {"type": tip, "data": data, "count": len(data), **ek}


def bos(tip: str, mesaj: str) -> dict:
    """Sonuç yoksa: modele NEDEN boş olduğunu söyle.

    Boş liste dönmek modeli 'veri yok' diye uydurmaya itiyor; açık bir not
    daha dürüst cevap ürettiriyor.
    """
    from services.chatbot import kimlik
    if (ust := kimlik.butce()) is not None:
        # #33: boşluğun sebebi bütçe olabilir — model "hiç yok" demesin, sınırı söylesin.
        mesaj += (f" NOT: Kullanıcının bütçe modu AÇIK ({ust} TL üstü gösterilmiyor); sonuç bu yüzden "
                  "boş olabilir. 'Hiç yok' DEME; bütçe sınırını söyle, Keşfet'teki ₺ hapından "
                  "kapatılabileceğini belirt.")
    return {"type": tip, "data": [], "count": 0, "note": mesaj}


# ---------------------------------------------------------------------------
# Chef v2 hız: işletme ADINI araç içinde kimliğe çevir (hafiza/chef-v2.md §17)
# ---------------------------------------------------------------------------
async def isletme_idleri(business_ids: "list[str] | None",
                         business_names: "list[str] | None") -> "list[UUID]":
    """`business_ids` ile `business_names`'i birleştirip geçerli UUID listesi döner.

    NEDEN: menü/en ucuz/karşılaştırma sorularında model önce get_business_id_by_name'i
    çağırıp ayrı bir LLM turu harcıyordu (~1,5 sn). Ad doğrudan verilirse kimlik burada
    çözülür. Önce tam ad eşleşmesi (tek istek), bulunamayan her ad için ad araması.
    Bozuk/uydurma id'ler sessizce atılır (eski `_uuidler` davranışı)."""
    ids: list[UUID] = []
    for d in business_ids or []:
        try:
            ids.append(UUID(str(d)))
        except (ValueError, TypeError):
            continue
    adlar = [a.strip() for a in (business_names or []) if a and a.strip()]
    if adlar:
        bulunan = await business_repo.find_by_names(db.business_http(), adlar)
        kalan = {a.casefold() for a in adlar} - {(r.get("business_name") or "").casefold() for r in bulunan}
        for r in bulunan:
            ids.append(UUID(str(r["business_id"])))
        for ad in adlar:
            if ad.casefold() in kalan:
                yakin = await business_repo.list_businesses(db.business_http(), siralama="puan", text=ad, limit=1)
                if yakin:
                    ids.append(UUID(str(yakin[0]["business_id"])))
    tekil: list[UUID] = []
    for i in ids:
        if i not in tekil:
            tekil.append(i)
    return tekil
