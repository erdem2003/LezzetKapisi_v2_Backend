"""
LangGraph akışı — chatbot'un beyni.

AKIŞ:

    START → rag_check → model ⇄ tools → response_generator → END

  rag_check          : soruyla ilgili belgeleri getirir (bağlam olarak)
  model              : bağlam + tool'lara sahip LLM; neye ihtiyacı varsa çağırır
  tools              : çağrılan tool'ları çalıştırır, sonucu modele geri verir
  response_generator : toplanan veriyi doğal Türkçeye çevirir

v1'DEKİ DALLANMA KALDIRILDI — NEDEN:
  v1'de rag_check bir EŞİĞE (0.55) bakıp ya rag_response'a ya model'e dallanıyordu.
  Ölçtük, eşik güvenilir ayırmıyor. Gerçek skorlar:

      "projeyi kimler geliştirdi"  → doğru belge 0.428  (eşiğin ALTINDA, kaçardı)
      "doğrulama kodu gelmedi"     → doğru belge 0.476  (eşiğin ALTINDA, kaçardı)
      "en ucuz yemek hangisi"      → ALAKASIZ belge 0.483 (eşik düşürülse yakalanırdı)

  Yani eşiği düşürmek tool sorularını RAG'e kaçırıyor, yüksek tutmak gerçek RAG
  sorularını kaçırıyor — tek bir sayı bu ikisini ayıramıyor.

  Çözüm: dallanma yok. İlgili belgeler MODELE BAĞLAM olarak verilir, karar modelin
  olur — uygulamanın nasıl çalıştığına dair soruyu bağlamdan cevaplar, veri
  sorusunda tool çağırır. Eşik ayarına bağımlılık ortadan kalkar.

İKİ AYRIM VAR, karıştırılmamalı:
  - `final_response.data` MOBİLE gider (kart çizmek için yapısal veri)
  - `final_response.text` KULLANICIYA gösterilir (modelin yazdığı cümle)

v1'E GÖRE DEĞİŞENLER:
  1. Tool'lar async (asyncpg) → düğümler de async; `ainvoke` ile çalışır.
  2. Kullanıcı KONUMU state'te taşınır ve sistem mesajına yazılır. Böylece model
     "yakınımdaki" sorusunda enlem/boylamı kullanıcıya sormaz, elindekini kullanır.
  3. Tool döngüsüne üst sınır kondu (sonsuz döngü koruması).
"""

import json
import logging
from typing import Annotated, Literal, Optional, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from langgraph.graph.message import add_messages

from services.chatbot.config import settings
from services.chatbot.tools import TOOLS_BY_NAME, TOOLS_LIST

log = logging.getLogger("chatbot")

# Model bir turda tool çağırıp sonucu görünce tekrar tool isteyebilir. Bu normaldir
# ama bir hata durumunda sonsuza kadar sürebilir — üst sınır koyuyoruz.
MAX_TOOL_TURU = 5

# RAG: kaç belge getirilsin, kaçı bağlama konsun, alt taban ne olsun.
# Taban DÜŞÜK tutulur (eleme değil, çöp filtresi): kararı model veriyor.
RAG_GETIR = 6
RAG_KULLAN = 3
RAG_TABAN = 0.35


# ---------------------------------------------------------------------------
# Durum (state)
# ---------------------------------------------------------------------------
ResponseType = Literal[
    "text", "category_list", "food_list", "business_list",
    "city_list", "comparison_food", "comparison_business", "error",
]


class FinalResponse(TypedDict, total=False):
    type: ResponseType
    text: Optional[str]
    data: Optional[list]


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    final_response: Optional[FinalResponse]
    used_tools: list[str]
    rag_context: Optional[str]
    user_location: Optional[dict]   # {"latitude": .., "longitude": ..} | None
    tool_turu: int


# ---------------------------------------------------------------------------
# Tembel kurulum — import anında OpenAI'ye bağlanma
# ---------------------------------------------------------------------------
# Neden tembel: modül import edilirken anahtar okunup istemci kurulursa, anahtar
# yokken servis HİÇ açılmaz (testler de import edemez). Bu şekilde servis kalkar,
# yalnızca sohbet ucu hata verir.
_llm: "ChatOpenAI | None" = None
_llm_tools = None
_vectorstore = None
_vectorstore_denendi = False


def llm() -> ChatOpenAI:
    global _llm
    if _llm is None:
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY tanımlı değil; chatbot çalışamaz.")
        _llm = ChatOpenAI(model=settings.chat_model, api_key=settings.openai_api_key)
    return _llm


def llm_with_tools():
    global _llm_tools
    if _llm_tools is None:
        _llm_tools = llm().bind_tools(TOOLS_LIST)
    return _llm_tools


def vectorstore():
    """Chroma deposunu açar. Yoksa/bozuksa None döner → RAG atlanır.

    RAG İSTEĞE BAĞLIDIR: vektör DB henüz kurulmamışsa chatbot yine çalışır,
    yalnızca 'proje hakkında' türü sorularda tool'lara düşer.
    """
    global _vectorstore, _vectorstore_denendi
    if _vectorstore_denendi:
        return _vectorstore
    _vectorstore_denendi = True
    try:
        from langchain_chroma import Chroma
        from langchain_openai import OpenAIEmbeddings

        # collection_metadata build.py ile AYNI olmalı (cosine) — farklıysa Chroma
        # koleksiyonu açmayı reddeder ve RAG sessizce devre dışı kalır.
        _vectorstore = Chroma(
            collection_name=settings.chroma_collection,
            embedding_function=OpenAIEmbeddings(
                model=settings.embedding_model, api_key=settings.openai_api_key
            ),
            persist_directory=settings.chroma_dir,
            collection_metadata={"hnsw:space": "cosine"},
        )
    except Exception as e:
        log.warning("Vektor DB acilamadi, RAG atlanacak: %s", e)
        _vectorstore = None
    return _vectorstore


# ---------------------------------------------------------------------------
# Sistem mesajı
# ---------------------------------------------------------------------------
SISTEM_TALIMATI = """Sen Lezzet Kapısı uygulamasının yemek ve işletme asistanısın.
Kullanıcılara işletme ve yemek önerir, karşılaştırır, puanlarını anlatırsın.

VERİYE SADECE TOOL'LARLA ULAŞ. Elinde tool sonucu yokken işletme/yemek adı,
fiyat veya puan UYDURMA. Veri bulunamazsa bunu açıkça söyle.

PARALEL KULLANIM:
- Birden çok bağımsız bilgi gerekiyorsa tool'ları aynı anda çağır.
- Birden çok işletme için tek tek çağırma; liste parametresi kullan.
  Örnek: get_business_id_by_name(names=["Aspava","Burger King"])

KARŞILAŞTIRMA — YEMEK (sırayı bozma):
1. get_business_id_by_name(names=[...]) → tüm id'ler tek çağrıda
2. İlgili yemek tool'u (ör. get_cheapest_foods(business_ids=[...], k=1))
3. compare_foods(menu_ids=[...]) → SON ADIM
Son adımdan sonra başka tool çağırma.

KARŞILAŞTIRMA — İŞLETME:
1. get_business_id_by_name(names=[...])
2. compare_businesses(business_ids=[...]) → SON ADIM

ETİKETLER: get_business_labels şikâyet/övgü sayaçları verir (hijyen, kurye,
kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz).
Sayı yüksekse o konuda çok yorum var demektir; kesin yargı gibi sunma.

YAZIM: Türkçe, kısa ve samimi. ID, URL veya teknik alan adı GÖSTERME.
Fiyatları "185 TL" gibi yaz. Puanları bir ondalıkla ver."""


def _sistem_mesaji(state: AgentState) -> SystemMessage:
    icerik = SISTEM_TALIMATI

    baglam = state.get("rag_context")
    if baglam:
        # Ayrım açıkça yazılmalı: bu notlar uygulamanın NASIL ÇALIŞTIĞINI anlatır,
        # işletme/yemek VERİSİ değildir. Yoksa model "en ucuz yemek" sorusuna da
        # bu notlardan cevap uydurmaya kalkar.
        icerik += f"""

BİLGİ NOTLARI (uygulamanın nasıl çalıştığına dair):
{baglam}

Bu notları YALNIZCA uygulama, proje, puanlama kuralları ve kullanım soruları için
kullan. Somut işletme/yemek verisi (isim, fiyat, puan, konum) için MUTLAKA tool çağır —
notlarda böyle veri yoktur. Notlar soruyu karşılamıyorsa notları hiç kullanma."""

    konum = state.get("user_location")
    if konum and konum.get("latitude") is not None:
        # Konum SORULMAZ, verilir: model enlem/boylamı kullanıcıdan istemesin.
        icerik += (
            f"\n\nKULLANICININ KONUMU BİLİNİYOR: "
            f"latitude={konum['latitude']}, longitude={konum['longitude']}. "
            f"'Yakınımda' türü sorularda get_nearby_businesses'ı BU değerlerle çağır."
        )
    else:
        icerik += (
            "\n\nKullanıcının konumu BİLİNMİYOR. 'Yakınımda' diye sorarsa "
            "konum izni gerektiğini söyle ve şehir/ilçe sorarak devam et; "
            "enlem/boylam İSTEME."
        )
    return SystemMessage(content=icerik)


# ---------------------------------------------------------------------------
# Düğümler
# ---------------------------------------------------------------------------
async def rag_check_node(state: AgentState) -> dict:
    """Soruyla ilgili belgeleri getirir ve bağlam olarak state'e koyar.

    Karar VERMEZ (v1'de veriyordu) — yalnızca en alakalı birkaç belgeyi toplar.
    Alt taban (`rag_threshold`) tamamen alakasız belgeleri eler ki modelin
    prompt'u gereksiz metinle şişmesin.
    """
    store = vectorstore()
    if store is None:
        return {"rag_context": None}

    soru = state["messages"][-1].content
    try:
        sonuclar = store.similarity_search_with_relevance_scores(soru, k=RAG_GETIR)
    except Exception as e:
        log.warning("RAG aramasi basarisiz: %s", e)
        return {"rag_context": None}

    secilen = [d for d, s in sonuclar if s >= RAG_TABAN][:RAG_KULLAN]
    if not secilen:
        return {"rag_context": None}

    log.info("RAG: %d belge baglama eklendi", len(secilen))
    return {"rag_context": "\n\n---\n\n".join(d.page_content for d in secilen)}


async def call_model_node(state: AgentState) -> dict:
    cevap: AIMessage = await llm_with_tools().ainvoke(
        [_sistem_mesaji(state)] + state["messages"]
    )

    # Tool istemediyse sohbet burada biter; metni doğrudan kullan.
    if not cevap.tool_calls:
        son = dict(state.get("final_response") or {})
        son.setdefault("type", "text")
        son["text"] = cevap.content
        return {"messages": [cevap], "final_response": son}

    return {"messages": [cevap]}


def should_continue_edge(state: AgentState) -> str:
    mesajlar = state["messages"]
    if not mesajlar:
        return "end"
    if state.get("tool_turu", 0) >= MAX_TOOL_TURU:
        log.warning("Tool turu sinirina ulasildi (%d), cevaba geciliyor", MAX_TOOL_TURU)
        return "end"
    return "continue" if getattr(mesajlar[-1], "tool_calls", None) else "end"


async def call_tool_node(state: AgentState) -> dict:
    """Modelin istediği tool'ları çalıştırır, sonuçları ToolMessage olarak döndürür.

    Aynı turda birden çok liste dönerse BİRLEŞTİRİLİR (ör. iki işletmenin
    yemekleri tek listede toplanır) — mobil tek kart listesi bekliyor.
    """
    cikti: list[ToolMessage] = []
    son: FinalResponse = dict(state.get("final_response") or {})
    kullanilan = list(state.get("used_tools") or [])

    birikmis: list = []
    birikmis_tip: "str | None" = None

    for cagri in getattr(state["messages"][-1], "tool_calls", []):
        arac = TOOLS_BY_NAME.get(cagri["name"])
        if arac is None:
            cikti.append(ToolMessage(
                content=json.dumps({"error": f"Bilinmeyen tool: {cagri['name']}"}),
                name=cagri["name"], tool_call_id=cagri["id"],
            ))
            continue

        try:
            sonuc = await arac.ainvoke(cagri["args"])
        except Exception as e:
            # Tool patlarsa akış durmasın: modele hatayı bildir, kendisi toparlasın.
            log.error("Tool hatasi %s: %s", cagri["name"], e)
            sonuc = {"type": "error", "data": [], "note": f"Tool çalıştırılamadı: {e}"}

        kullanilan.append(cagri["name"])
        tip = sonuc.get("type")
        veri = sonuc.get("data", [])

        if tip in ("comparison_food", "comparison_business"):
            # Karşılaştırma SON ADIMDIR; birikeni ezer.
            son = {"type": tip, "data": veri}
            birikmis, birikmis_tip = [], None
        elif tip in ("food_list", "business_list", "category_list", "city_list") and veri:
            if birikmis_tip == tip:
                birikmis.extend(veri)
            else:
                birikmis, birikmis_tip = list(veri), tip
            son = {"type": tip, "data": birikmis}

        cikti.append(ToolMessage(
            content=json.dumps(sonuc, ensure_ascii=False),
            name=cagri["name"], tool_call_id=cagri["id"],
        ))

    return {
        "messages": cikti,
        "final_response": son,
        "used_tools": kullanilan,
        "tool_turu": state.get("tool_turu", 0) + 1,
    }


async def generate_response_node(state: AgentState) -> dict:
    """Toplanan yapısal veriyi kullanıcıya doğal Türkçeyle anlatır."""
    son: FinalResponse = dict(state.get("final_response") or {})

    # Tool hiç çalışmadıysa metin zaten model düğümünde yazıldı.
    if not son.get("data"):
        son.setdefault("type", "text")
        son.setdefault("text", "Bu konuda elimde bilgi yok.")
        return {"final_response": son}

    istek = f"""Aşağıdaki sonuçları kullanıcıya doğal ve samimi bir dille anlat.
ID, URL veya teknik alan adı GÖSTERME. Fiyatları "185 TL" gibi yaz.
Kısa tut; listeyi zaten ekranda görecek, sen özetle ve öner.

Sonuçlar: {json.dumps(son.get("data"), ensure_ascii=False)[:4000]}"""
    cevap = await llm().ainvoke([SystemMessage(content=istek)])
    son["text"] = cevap.content
    return {"final_response": son}


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------
def _kur():
    g = StateGraph(AgentState)
    g.add_node("rag_check", rag_check_node)
    g.add_node("model", call_model_node)
    g.add_node("tools", call_tool_node)
    g.add_node("response_generator", generate_response_node)

    g.add_edge(START, "rag_check")
    g.add_edge("rag_check", "model")
    g.add_conditional_edges("model", should_continue_edge,
                            {"continue": "tools", "end": "response_generator"})
    g.add_edge("tools", "model")
    g.add_edge("response_generator", END)
    return g.compile()


graph = _kur()


async def sor(soru: str, konum: "dict | None" = None) -> FinalResponse:
    """Dışarıya açılan tek giriş: soru → yapısal cevap.

    Router bunu çağırır; graph'ın iç detayları dışarı sızmaz.
    """
    from langchain_core.messages import HumanMessage

    sonuc = await graph.ainvoke({
        "messages": [HumanMessage(content=soru)],
        "final_response": None,
        "used_tools": [],
        "rag_context": None,
        "user_location": konum,
        "tool_turu": 0,
    })
    cevap = sonuc.get("final_response") or {"type": "text", "text": "Bir sorun oluştu."}
    cevap["used_tools"] = sonuc.get("used_tools", [])
    return cevap
