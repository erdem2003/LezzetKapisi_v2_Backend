"""
Kişiselleştirme tool'ları (#14) — "senin damak zevkine göre".

⚠️ KİMLİK PARAMETRE DEĞİL: hiçbir tool `user_id` almıyor. Kimlik `kimlik.kim()` ile
istek bağlamından okunuyor ve JWT'den geliyor. Gerekçe `services/chatbot/kimlik.py`'de:
parametre olsaydı DEĞERİ MODEL üretirdi ve kullanıcı "şu id'nin geçmişini göster"
yazarak başkasının verisini isteyebilirdi.

TOOL SAYISI DİSİPLİNİ: 30 tool vardı, 3 ekleniyor (33). Liste uzadıkça model doğru
seçim yapmakta zorlanıyor; bu yüzden "geçmişim", "damak profilim", "bana öner" üç
AYRI soru olduğu için üç tool — daha fazlası bölünmezdi.
"""

from langchain_core.tools import tool

from services.chatbot import kimlik
from services.chatbot import db
from services.chatbot.repository import menu_repo
from services.chatbot.tools.common import (
    bos,
    isletme_adlarini_ekle,
    satirlar,
    yanit,
)

# Kimlik yoksa (kuru cagri, test, baglam kurulmamis) modele soylenecek not.
# Sessizce bos donmek modeli "verin yok" diye uydurmaya iterdi.
_KIMLIKSIZ = "Kullanıcı bilgisi alınamadı; kişiselleştirilmiş cevap verilemiyor."


@tool
async def get_my_taste_profile() -> dict:
    """Kullanicinin damak profilini dondurur: en cok begendigi yemek kategorileri,
    kac oy verdigi ve ortalama kac puan verdigi.

    Kullanici "benim damak zevkim ne", "neleri seviyorum", "profilim nasil",
    "ben nasil bir kullaniciyim" dediginde cagir. Ayrica oneri yapmadan once
    baglami anlamak icin de kullanilabilir."""
    uid = kimlik.kim()
    if not uid:
        return bos("taste_profile", _KIMLIKSIZ)

    profil = await menu_repo.user_taste_profile(db.menu_http(), uid)
    if not profil["toplam_oy"]:
        return bos(
            "taste_profile",
            "Kullanıcı henüz hiçbir yemeğe puan vermemiş; damak profili oluşmamış.",
        )
    return yanit("taste_profile", profil["begendigi_kategoriler"],
                 toplam_oy=profil["toplam_oy"],
                 ortalama_verilen_puan=profil["ortalama_verilen_puan"])


@tool
async def get_my_tried_foods(limit: int = 10) -> dict:
    """Kullanicinin daha once puanladigi yemekleri dondurur (en yuksek puandan basa).

    Kullanici "ne yemistim", "gecmisim", "puanladiklarim", "en cok begendigim yemek
    neydi" dediginde cagir."""
    uid = kimlik.kim()
    if not uid:
        return bos("food_list", _KIMLIKSIZ)

    rows = await menu_repo.user_tried_foods(db.menu_http(), uid, min(limit, 20))
    if not rows:
        return bos("food_list", "Kullanıcı henüz hiçbir yemeği puanlamamış.")
    return yanit("food_list", await isletme_adlarini_ekle(satirlar(rows)))


@tool
async def recommend_for_me(limit: int = 5) -> dict:
    """Kullanicinin BEGENDIGI kategorilerde, HENUZ DENEMEDIGI yuksek puanli yemekleri
    onerir.

    Kullanici "bana ne onerirsin", "ne yesem", "benim icin bir seyler bul",
    "sevecegim bir yemek soyle" dediginde cagir.

    Her onerinin `gerekce` listesi var (kategori uyumu, yildiz, F/P, yorum).
    Kullanici "neden bunlar / neden bunu onerdin" derse SADECE bu maddeleri
    kendi cumlenle anlat; gerekce UYDURMA.

    Not: kullanici hic puan vermemisse oneri uretilemez (soguk baslangic) — bu
    durumda bos doner ve modele sebebi soylenir."""
    uid = kimlik.kim()
    if not uid:
        return bos("food_list", _KIMLIKSIZ)

    rows = await menu_repo.user_recommendations(db.menu_http(), uid, min(limit, 15))
    if not rows:
        return bos(
            "food_list",
            "Öneri üretilemedi: kullanıcı henüz yeterince yemek puanlamamış. "
            "Birkaç yemeğe puan verdikten sonra kişiselleştirilmiş öneri gelir.",
        )
    return yanit("food_list", await isletme_adlarini_ekle(satirlar(rows)))


# ⚠️ BU LISTEYI DOLDURMAYI UNUTMA: tool yazilip listeye eklenmezse kod calisir,
# test gecer ama MODEL TOOL'U HIC GORMEZ. Bu depoda en sik yapilan hata.
KISISEL_TOOLS = [
    get_my_taste_profile,
    get_my_tried_foods,
    recommend_for_me,
]
