"""
Chef v2 kalıcı hafıza istemcisi (hafiza/chef-v2.md §23) — Defter + sohbet geçmişi user_db'de.

Chef DB'ye bağlanmaz; user servisinin iç uçlarını çağırır. HER ŞEY BEST-EFFORT: user servisi
yoksa/yavaşsa (3 sn) hafıza yokmuş gibi devam edilir, Chef cevap vermeye devam eder.

Akış (routers/chatbot.py):
  soru gelmeden    baglam()      → Defter özeti + rıza durumu (prompt bağlamına girer)
  oturum boşsa     eski_sohbet() → Redis'te düşmüş eski sohbetin son mesajları (Figma 38)
  cevaptan sonra   tur_kaydet()  → rıza varsa turu geçmişe yazar (arka planda)
                   bilgi_cikar() → rıza varsa ve soru tercih ipucu taşıyorsa, LLM'den kalıcı
                                   tercihleri çıkarıp Defter'e yazar (arka planda)

Hassasiyet (alerji vb.) Tadım tarafından ÇIKARILMAZ (KVKK kararı; user_db CHECK ile de zorlu):
çıkarıcı yalnız "tercih"/"not" üretir.
"""

import json
import logging
import re

from shared.internal_token import internal_headers

from services.chatbot import db

log = logging.getLogger("chatbot")

# Çıkarıcıyı her turda çalıştırmak her soruya bir LLM çağrısı eklerdi. Yalnız kalıcı bir tercih
# söylenmiş olabilecek sorularda çalışır (ipucu yoksa maliyet 0).
_IPUCU = re.compile(
    r"sevmem|sevmiyorum|severim|seviyorum|bayılırım|vejetaryen|vegan|acı|bütçe|öğrenciyim|"
    r"çocuk|glutensiz|laktoz|diyet|her zaman|genelde|asla|tercih", re.IGNORECASE,
)


async def _istek(yontem: str, yol: str, **kw):
    istemci = db.user_http()
    if istemci is None:
        return None
    try:
        r = await istemci.request(yontem, yol, headers=internal_headers(), **kw)
        r.raise_for_status()
        return r.json() if r.content else {}
    except Exception as e:  # noqa: BLE001 — hafıza best-effort; Chef bundan etkilenmez
        log.warning("chef hafiza istegi basarisiz (%s %s): %s", yontem, yol.split("/users/")[0], e)
        return None


async def baglam(kullanici: str) -> dict:
    """{"acik": bool, "soruldu": bool, "bilgiler": [{"tur","metin"}]} — hata olursa boş."""
    sonuc = await _istek("GET", f"/user-api/internal/users/{kullanici}/chef-baglam")
    return sonuc if isinstance(sonuc, dict) else {"acik": False, "soruldu": True, "bilgiler": []}


async def eski_sohbet(kullanici: str, sohbet_id: str) -> list[dict]:
    """Redis oturumu düşmüş sohbetin son 12 mesajı (rıza varken yazılmışsa)."""
    sonuc = await _istek("GET", f"/user-api/internal/users/{kullanici}/chef-sohbet/{sohbet_id}",
                         params={"limit": 12})
    return sonuc if isinstance(sonuc, list) else []


async def tur_kaydet(kullanici: str, sohbet_id: str, soru: str, cevap: dict) -> None:
    from services.chatbot.oturum import kart_ozeti
    await _istek("POST", f"/user-api/internal/users/{kullanici}/chef-sohbet/{sohbet_id}/tur", json={
        "soru": soru[:2000], "cevap": (cevap.get("text") or "")[:8000],
        "kartlar": (kart_ozeti(cevap.get("data")) or None),
    })


async def bilgi_cikar(kullanici: str, soru: str) -> None:
    """Kullanıcının kalıcı tercihini (ör. "acı sevmem", "öğrenciyim, bütçem dar") Defter'e yazar."""
    if not _IPUCU.search(soru or ""):
        return
    try:
        from langchain_core.messages import SystemMessage
        from services.chatbot.graph import llm
        istek = (
            "Kullanıcının yemek asistanına yazdığı mesajdan YALNIZ kalıcı tercihleri çıkar "
            "(sevdiği/sevmediği tat ve mutfak, bütçe, kimlerle yediği, beslenme tarzı). Tek seferlik "
            "istekleri ('bu akşam pizza') ALMA. Alerji/sağlık bilgisi ALMA. Yeni bilgi uydurma. "
            'Yalnız JSON dön: {"tercihler": ["kısa cümle", ...]} (en fazla 3, yoksa boş liste).\n\n'
            f"Mesaj: {soru}"
        )
        cevap = await llm().ainvoke([SystemMessage(content=istek)])
        metin = (cevap.content or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        tercihler = json.loads(metin).get("tercihler", [])[:3]
    except Exception as e:  # noqa: BLE001
        log.warning("chef tercih cikarilamadi: %s", e)
        return
    for t in tercihler:
        if isinstance(t, str) and 0 < len(t.strip()) <= 200:
            await _istek("POST", f"/user-api/internal/users/{kullanici}/chef-defter",
                         json={"tur": "tercih", "metin": t.strip()})


def baglam_metni(bilgiler: list[dict], butce: "int | None" = None) -> str:
    """Prompt bağlamına giren Defter özeti. Hassasiyetler ayrı ve KESİN kural olarak verilir.
    #33 bütçe modu açıksa üst fiyat da kural olarak eklenir."""
    ek = (f"BÜTÇE MODU AÇIK: yalnız {butce} TL ve altındaki yemekleri öner; fiyat araçlarına "
          f"max_price={butce} ver. Pahalı bir yer sorulursa bütçeyi aştığını söyle." if butce else "")
    if not bilgiler:
        return ek
    hassas = [b["metin"] for b in bilgiler if b.get("tur") == "hassasiyet"]
    diger = [b["metin"] for b in bilgiler if b.get("tur") != "hassasiyet"]
    satirlar = []
    if diger:
        satirlar.append("TADIM'IN BİLDİKLERİ (Defter, kullanıcıya özel): " + "; ".join(diger))
    if hassas:
        satirlar.append("HASSASİYETLER (kullanıcı kendisi girdi, KESİNLİKLE uy; uyumsuz yemeği önerme, "
                        "emin değilsen belirt): " + "; ".join(hassas))
    if ek:
        satirlar.append(ek)
    return "\n".join(satirlar)
