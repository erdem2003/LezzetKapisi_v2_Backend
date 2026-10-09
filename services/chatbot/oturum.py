"""
Chef oturum hafızası (hafiza/chef-v2.md §15 — v1).

NE: aynı sohbetin önceki turları bir sonraki soruya bağlam olarak verilir; "ikincisinin
menüsü", "en ucuzu hangisi" gibi takip soruları çalışır.

KARARLAR:
  * Depo: Cache Redis, anahtar `chef:oturum:{kullanıcı}:{sohbet_id}`, 24 saat. LangGraph'ın
    Redis checkpointer'ı Redis Stack (RedisJSON/RediSearch) istediği için kendi basit depomuz.
    Bellek baskısında (allkeys-lru) silinirse sohbet sıfırdan başlar — oturum için kabul.
  * Anahtarda KULLANICI KİMLİĞİ var: sohbet_id'yi tahmin eden biri başkasının sohbetini okuyamaz.
  * Son 12 mesaj (6 tur) tutulur; taşan eski kısım YANITTAN SONRA arka planda özetlenir.
  * Asistan mesajına ekranda gösterilen kartların adları da yazılır ("ikincisi" çözülsün diye).
  * sohbet_id sunucu üretir; istemci geri yollar. Gelmezse ya da bulunamazsa yeni sohbet.

Redis yoksa/hatalıysa hafıza sessizce devre dışı kalır (shared/cache best-effort) — Chef çalışır.
"""

import asyncio
import logging
import re
import uuid

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from shared import cache

log = logging.getLogger("chatbot")

SURE_S = 24 * 3600
TUTULAN_MESAJ = 12
_SOHBET_ID = re.compile(r"^[0-9a-f]{32}$")
# Sıra önemli: yemek kartında hem food_name hem business_name var; önce yemeğin adı.
_KART_ADI = ("food_name", "business_name", "city_name", "district_name", "category_name", "name")


def _anahtar(kullanici: str, sohbet_id: str) -> str:
    return f"chef:oturum:{kullanici}:{sohbet_id}"


def yeni_sohbet_id() -> str:
    return uuid.uuid4().hex


def gecerli_mi(sohbet_id: "str | None") -> bool:
    return bool(sohbet_id) and bool(_SOHBET_ID.match(sohbet_id))


def kart_ozeti(veri: "list | None", en_fazla: int = 5) -> str:
    """Ekrana çizilen kartların kısa listesi: "1) Kordon Lezzet, 2) Konya Sofrası"."""
    adlar = []
    for oge in (veri or [])[:en_fazla]:
        if isinstance(oge, dict):
            ad = next((oge[k] for k in _KART_ADI if oge.get(k)), None)
            if ad:
                ek = f" ({oge['business_name']})" if oge.get("food_name") and oge.get("business_name") else ""
                adlar.append(f"{len(adlar) + 1}) {ad}{ek}")
    return ", ".join(adlar)


def isletme_kimlikleri(veri: "list | None", en_fazla: int = 5) -> str:
    """Kartlardaki işletmelerin kimlikleri: model takip sorusunda ("bunların en ucuzu")
    aracı aynı işletmeyle sınırlayabilsin diye. Kullanıcıya gösterilmez (talimatta yazılı)."""
    gorulen: dict = {}
    for oge in (veri or []):
        if isinstance(oge, dict) and oge.get("business_name") and oge.get("business_id"):
            gorulen.setdefault(oge["business_name"], str(oge["business_id"]))
        if len(gorulen) >= en_fazla:
            break
    return "; ".join(f"{ad}={k}" for ad, k in gorulen.items())


async def yukle(kullanici: str, sohbet_id: str) -> dict:
    kayit = await cache.get_json(_anahtar(kullanici, sohbet_id))
    return kayit if isinstance(kayit, dict) else {"ozet": None, "mesajlar": []}


def mesajlara_cevir(kayit: dict) -> list[BaseMessage]:
    """Depodaki sohbeti LangChain mesajlarına çevirir (yeni sorudan ÖNCE gelir)."""
    mesajlar: list[BaseMessage] = []
    if kayit.get("ozet"):
        mesajlar.append(SystemMessage(content=f"ÖNCEKİ KONUŞMANIN ÖZETİ: {kayit['ozet']}"))
    for m in kayit.get("mesajlar", []):
        if m.get("rol") == "kullanici":
            mesajlar.append(HumanMessage(content=m["metin"]))
        else:
            metin = m.get("metin") or ""
            if m.get("kartlar"):
                metin += f"\n[Ekranda gösterilen kartlar: {m['kartlar']}]"
            if m.get("isletmeler"):
                metin += f"\n[İşletme kimlikleri — kullanıcıya gösterme: {m['isletmeler']}]"
            mesajlar.append(AIMessage(content=metin))
    return mesajlar


async def kaydet(kullanici: str, sohbet_id: str, soru: str, cevap: dict) -> None:
    """Turu ekler; 12 mesajı aşan eski kısım arka planda özetlenir."""
    kayit = await yukle(kullanici, sohbet_id)
    kayit.setdefault("mesajlar", []).extend([
        {"rol": "kullanici", "metin": soru},
        {"rol": "asistan", "metin": cevap.get("text") or "", "kartlar": kart_ozeti(cevap.get("data")),
         "isletmeler": isletme_kimlikleri(cevap.get("data"))},
    ])
    tasan = kayit["mesajlar"][:-TUTULAN_MESAJ]
    kayit["mesajlar"] = kayit["mesajlar"][-TUTULAN_MESAJ:]
    await cache.set_json(_anahtar(kullanici, sohbet_id), kayit, SURE_S)
    if tasan:
        asyncio.create_task(_ozetle(kullanici, sohbet_id, kayit.get("ozet"), tasan))


async def _ozetle(kullanici: str, sohbet_id: str, eski_ozet: "str | None", tasan: list[dict]) -> None:
    """Taşan mesajları önceki özetle birleştirip kısa bir özet yazar (gpt-4o-mini, istek dışı)."""
    try:
        from services.chatbot.graph import llm
        metin = "\n".join(f"{'Kullanıcı' if m['rol'] == 'kullanici' else 'Asistan'}: {m['metin']}"
                          + (f" [kartlar: {m['kartlar']}]" if m.get("kartlar") else "") for m in tasan)
        istek = ("Aşağıdaki yemek sohbetini en fazla 4 cümleyle özetle. Kullanıcının tercihlerini "
                 "(acı, bütçe, konum, kimlerle) ve konuşulan işletme/yemek adlarını KORU; yeni bilgi ekleme.\n\n"
                 + (f"Önceki özet: {eski_ozet}\n\n" if eski_ozet else "") + metin)
        cevap = await llm().ainvoke([SystemMessage(content=istek)])
        kayit = await yukle(kullanici, sohbet_id)
        kayit["ozet"] = cevap.content
        await cache.set_json(_anahtar(kullanici, sohbet_id), kayit, SURE_S)
    except Exception as e:  # noqa: BLE001 — özet best-effort; sohbet bundan etkilenmez
        log.warning("oturum ozeti yazilamadi: %s", e)
