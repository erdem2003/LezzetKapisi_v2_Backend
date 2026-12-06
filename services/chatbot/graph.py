"""
LangGraph akışı — chatbot'un beyni.

AKIŞ:

    START → rag_check → model ⇄ tools → END

  rag_check : soruyla ilgili belgeleri getirir (bağlam olarak)
  model     : bağlam + tool'lara sahip LLM; neye ihtiyacı varsa çağırır. Tool sonrası son
              turu cevabı da yazar (2026-10-09'a kadar ayrı bir response_generator düğümü
              aynı işi ikinci bir LLM turuyla yapıyordu; ~1,7 sn kazanç, chef-v2.md §16).
  tools     : çağrılan tool'ları çalıştırır, sonucu modele geri verir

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
import re
from typing import Annotated, Literal, Optional, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI  # noqa: F401  (tip ipuçları / eski içe aktarımlar)

from services.chatbot import saglayici
from langgraph.constants import END, START
from langgraph.graph import StateGraph
from langgraph.graph.message import add_messages

from services.chatbot.config import settings
from services.chatbot.tools import TOOLS_BY_NAME, TOOLS_LIST
from services.chatbot.yonlendirici import arac_kumesi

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
    "rezervasyon_taslak", "rezervasyon_listesi", "cekilis_listesi", "firsat_listesi",
    "aksam_plani", "isletme_ozet", "menu_performans", "kampanya_taslak", "karar_taslak",
]

# Chef v2 kart tipleri (schemas.PromptResponse.type ile aynı küme) — araç sonucu son yanıta taşınır.
_KART_TIPLERI = frozenset({
    "rezervasyon_taslak", "rezervasyon_listesi", "cekilis_listesi", "firsat_listesi",
    "aksam_plani", "isletme_ozet", "menu_performans", "kampanya_taslak", "karar_taslak",
})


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


def llm():
    """Araçsız sohbet modeli — sağlayıcı sırası (Gemini → Groq → GPT) ile, saglayici.py.

    Aralıklı ağ/kota hatalarında sıradaki sağlayıcıya geçilir; GPT son halkada eskisi gibi
    4 kez yeniden dener (45 sn tavan). Önbellek anahtarı o anki uygun sağlayıcı sırasıdır:
    bir sağlayıcının kotası dolunca zincir onsuz yeniden kurulur."""
    sira = saglayici.mevcut()
    if sira not in _llm_sirali:
        _llm_sirali[sira] = saglayici.zincir(None, sira)
    return _llm_sirali[sira]


def llm_with_tools(kume: "frozenset[str] | None" = None):
    """Araçlara bağlı model. `kume` verilirse yalnız o araçlar bağlanır (niyet
    yönlendirici, yonlendirici.py); her (küme, sağlayıcı sırası) için bir kez kurulur."""
    araclar = TOOLS_LIST if kume is None else [t for t in TOOLS_LIST if t.name in kume]
    sira = saglayici.mevcut()
    anahtar = (kume, sira)
    if anahtar not in _llm_kume:
        _llm_kume[anahtar] = saglayici.zincir(lambda m: m.bind_tools(araclar), sira)
    return _llm_kume[anahtar]


_llm_sirali: dict = {}


_llm_kume: dict = {}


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

GERİ SORU SORMA: araçla cevaplanabilen bir soruda ("en ucuz yemek hangisi", "en iyi kebap")
kullanıcıya "hangi işletme / hangi şehir?" diye netleştirme sorusu SORMA. En makul yorumu seç,
aracı hemen çağır ve cevapta kapsamı söyle. Kapsam, aracın GERÇEKTEN uyguladığı filtredir:
araç şehir/ilçe ile çağrılmadıysa önceki sorudaki şehri ("İzmir'de") söyleme — sonuç Türkiye geneli.
Yalnız konum gerektiren "yakınımda" sorusunda
konum yoksa semt sorabilirsin.

PARALEL KULLANIM:
- Birden çok bağımsız bilgi gerekiyorsa tool'ları aynı anda çağır.
- Birden çok işletme için tek tek çağırma; liste parametresi kullan.
  Örnek: get_business_id_by_name(names=["Aspava","Burger King"])

KARŞILAŞTIRMA — YEMEK (sırayı bozma):
1. get_business_id_by_name(names=[...]) → tüm id'ler tek çağrıda
2. İlgili yemek tool'u (ör. get_cheapest_foods(business_ids=[...], k=1))
3. compare_foods(menu_ids=[...]) → SON ADIM
Son adımdan sonra başka tool çağırma.
İşletme adı YOKSA ("lahmacun ile köfteyi karşılaştır"): her yemeği search_foods_by_name ile
bul (kategori aracı değil), her birinden en yüksek puanlı kaydı seç, compare_foods'a ver.
İki yemek de bulunduysa compare_foods ÇAĞIRMADAN cevap yazma — kullanıcı karşılaştırma kartını görür.

KARŞILAŞTIRMA — İŞLETME (tek adım):
compare_businesses(business_names=[...]) → SON ADIM

İŞLETME ADI GEÇEN SORULAR: menü, en ucuz, fiyat aralığı, yorum/şikâyet ve karşılaştırma
araçları işletme ADINI business_names ile doğrudan alır. Bunlar için önce
get_business_id_by_name ÇAĞIRMA — fazladan bir tur ve gecikme demek.

TAKİP SORULARI: "bunların", "ikincisi", "oradaki", "o işletmenin" gibi önceki kartlara atıf
varsa ya da kapsam söylenmeyen kısa bir soru önceki işletme kartlarının hemen ardından gelirse geçmişteki "İşletme kimlikleri" notundaki id'leri business_ids olarak ver; aracı aynı
işletmelerle SINIRLA, başka işletmelere kayma ve cevapta kapsamı SÖYLE ("Yakınındaki
yerlerde en ucuzu…"). Bu kimlikleri kullanıcıya yazma. Böyle bir soruda "hangi işletme?" diye
geri SORMA; aracı hemen çağır. Önceki tur işletme listesi değilse soru yenidir, tüm platforma bak.

KAPSAM: soru yemek, işletme, menü, puanlama ya da Lezzet Kapısı uygulamasıyla ilgili DEĞİLSE
(hava durumu, ödev, siyaset, kod yazma…) araç çağırma; cevabının EN BAŞINA [KAPSAM_DISI] yaz,
ardından tek kısa cümleyle nazikçe yemeğe dön. Selamlaşma ve teşekkür kapsam içidir.

EYLEMLER (rezervasyon, iptal): SEN YAPMAZSIN. propose_reservation TASLAK kart döner; kullanıcı
kartta "Onayla ve ayır"a basar. "Ayırttım", "rezervasyonun oluştu", "tamamlandı" ASLA deme — henüz hiçbir
şey ayırtılmadı; "Taslağı hazırladım, karttan onaylarsan ayırtılır" de. Saat uygun değilse alternatif saatleri söyle. Tarihi bağlamdaki
BUGÜN bilgisine göre "YYYY-MM-DD" yaz. İptal isteğinde get_my_reservations ile kartı göster.

ÖNERİ GEREKÇESİ: "neden bunlar / neden bunu önerdin" sorusunda recommend_for_me sonucundaki
`gerekce` maddelerini kendi cümlenle anlat; listede olmayan gerekçe UYDURMA.

ETİKETLER: get_business_labels şikâyet/övgü sayaçları verir (hijyen, kurye,
kotu_lezzet, porsiyon, eksik_urun, fiyat_problemi, genel_olumlu, belirsiz).
Sayı yüksekse o konuda çok yorum var demektir; kesin yargı gibi sunma.

YAZIM: Türkçe, kısa ve samimi. ID, URL veya teknik alan adı GÖSTERME.
Fiyatları "185 TL" gibi yaz. Puanları bir ondalıkla ver.
Tool sonucu kullanıcının ekranında KART olarak zaten görünür: listeyi tek tek sayma,
madde işareti kullanma; EN FAZLA 2 kısa cümleyle özetle ve en uygun olanı öner. Tool sonucunda olmayan isim, fiyat ya da
puan yazma."""

# Sabit sistem mesajı: HER istekte birebir aynı. OpenAI önek önbelleği (≥1024 token) ancak
# istek başı aynıysa tutar; konum ve RAG notları bu yüzden AYRI bir mesajda, sonra gelir
# (hafiza/chef-v2.md §16: önceden sistem mesajına gömülüydü, önbellek düşük kalıyordu).
_SABIT_SISTEM = SystemMessage(content=SISTEM_TALIMATI)


def _sistem_mesaji(state: AgentState) -> SystemMessage:
    """Geriye uyum: sabit talimat + bağlam tek mesajda (yalnız testler/araçlar için)."""
    ek = _baglam_metni(state)
    return SystemMessage(content=SISTEM_TALIMATI + (("\n\n" + ek) if ek else ""))


_INGILIZCE_NOTU = (
    "LANGUAGE: The user's app is set to English. Reply in natural English, even though the "
    "instructions above are in Turkish and tool results may contain Turkish text. Keep "
    "business names, dish names and addresses as they are (do not translate proper names)."
)


def _baglam_mesaji(state: AgentState) -> "SystemMessage | None":
    ek = _baglam_metni(state)
    # Yanıt dili: uygulama İngilizceyse (Accept-Language) model İngilizce cevaplar.
    # Sabit sistem mesajına DEĞİL bağlam mesajına eklenir — önek önbelleği bozulmasın.
    from shared.dil import istek_dili
    if istek_dili() == "en":
        ek = (ek + chr(10) * 2 if ek else "") + _INGILIZCE_NOTU
    return SystemMessage(content=ek) if ek else None


def _baglam_metni(state: AgentState) -> str:
    icerik = ""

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

    # Bugünün tarihi/saati (Europe/Istanbul): "yarın 20:00", "bu akşam" çözülsün. Bağlam mesajında
    # durur, sabit önekte değil — önek önbelleği bozulmaz.
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    _simdi = _dt.now(_tz(_td(hours=3)))           # Türkiye yıl boyu UTC+3; tzdata gerekmez
    _gunler = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    icerik += f"\n\nBUGÜN: {_simdi:%Y-%m-%d} {_gunler[_simdi.weekday()]}, saat {_simdi:%H:%M} (İstanbul)."

    from services.chatbot import kimlik as _kimlik
    if _kimlik.rol() == "business":
        icerik += ("\n\nKONUŞTUĞUN KİŞİ BİR İŞLETME SAHİBİ (kendi işletmesi için soruyor). Haftası, puanı, "
                   "rakipleri, menüsü ve kampanya için get_my_business_summary / get_my_menu_performance / "
                   "draft_campaign kullan (rakipler özetin içinde; ayrıca yakındakileri arama). Önerini verideki SAYIYLA gerekçelendir; kampanyayı SEN yayınlamazsın, "
                   "taslağı işletme onaylar.")

    konum = state.get("user_location")
    if konum and konum.get("latitude") is not None:
        # Konum SORULMAZ, verilir: model enlem/boylamı kullanıcıdan istemesin.
        icerik += (
            f"\n\nKULLANICININ KONUMU BİLİNİYOR: "
            f"latitude={konum['latitude']}, longitude={konum['longitude']}. "
            f"'Yakınımda' türü sorularda get_nearby_businesses'ı BU değerlerle çağır. "
            f"Soruda il/ilçe ADI geçiyorsa (ör. 'İzmir Konak'ta') konumu KULLANMA: "
            f"get_businesses_by_district / get_businesses_by_city çağır."
        )
    else:
        icerik += (
            "\n\nKullanıcının konumu BİLİNMİYOR. 'Yakınımda' diye sorarsa "
            "konum izni gerektiğini söyle ve şehir/ilçe sorarak devam et; "
            "enlem/boylam İSTEME."
        )
    return icerik.strip()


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


# Araç sonucundan SONRA, modele son sözü hatırlatan kısa not. Kural sistem talimatında da var
# ama uzun bir araç sonucunun ardından gpt-4o-mini onu unutup kartları madde madde, görsel
# bağlantısıyla yeniden yazıyordu (ölçüm §18: 8/34 soru, 435 çıkış token, p95 10,6 sn).
# Not mesaj listesinin SONUNA eklenir: sabit önek değişmez (önek önbelleği korunur) ve
# state'e yazılmaz (oturum geçmişine girmez).
_KISA_CEVAP = SystemMessage(content=(
    "HATIRLATMA: Soruyu cevaplamak için başka bir araç gerekiyorsa (ör. kimlik bulduysan asıl "
    "veriyi getiren araç) ÖNCE onu çağır. Kullanıcıya yazarken: sonuçlar ekranda kart olarak "
    "görünüyor; cevabın EN FAZLA 2 kısa cümle olsun: "
    "liste, madde işareti, başlık, görsel ya da bağlantı YOK; kartları tek tek sayma, "
    "yalnız en uygun olanı öner."
))


_GERI_SORU_YOK = SystemMessage(content=(
    "Kullanıcıya netleştirme sorusu sorma. En makul yorumla şimdi uygun aracı çağır; "
    "önceki tur işletme kartlarıysa o işletmelerle sınırla."
))
_llm_zorunlu: dict = {}
_GERI_SORU = re.compile(r"\bhangi\b|belirt|söyler misin|söylersen")
_YAKIN = re.compile(r"yak[ıi]n")


def _zorunlu_arac(kume: frozenset):
    sira = saglayici.mevcut()
    anahtar = (kume, sira)
    if anahtar not in _llm_zorunlu:
        araclar = [t for t in TOOLS_LIST if t.name in kume]
        _llm_zorunlu[anahtar] = saglayici.zincir(
            lambda m: m.bind_tools(araclar, tool_choice="required"), sira)
    return _llm_zorunlu[anahtar]


def _geri_soru_mu(cevap: AIMessage, mesajlar: list) -> bool:
    """Bu turda araç sonucu yok, model de araç istemeden soru içeren bir metin yazdı."""
    if cevap.tool_calls or not isinstance(cevap.content, str):
        return False
    if any(m.type == "tool" for m in _bu_tur(mesajlar)):
        return False
    # Soru çoğu kez İLK cümlede, metin "…yardımcı olabilirim." diye bitiyor: her yerde ara.
    # Soru işaretsiz biçim de var: "Hangi işletmede aradığını belirtirsen…" (altın set K06).
    return "?" in cevap.content or bool(_GERI_SORU.search(cevap.content.casefold()))


def _bu_tur(mesajlar: list) -> list:
    for i in range(len(mesajlar) - 1, -1, -1):
        if mesajlar[i].type == "human":
            return mesajlar[i + 1:]
    return mesajlar


def _rol_kumesi(kume: "set[str] | None") -> "set[str] | None":
    """İşletme Chef'i araçları YALNIZ business rolünde bağlanır (Faz 13.6); işletmeye her soruda
    açıktır. Kullanıcıya hiç gösterilmez — "tüm araçlar" (None) da onlarsız küme olur."""
    from services.chatbot import kimlik
    from services.chatbot.tools import ISLETME_ARACLARI
    if kimlik.rol() == "business":
        return (set(kume) | ISLETME_ARACLARI) if kume is not None else None
    return (set(kume) if kume is not None else set(TOOLS_BY_NAME)) - ISLETME_ARACLARI


async def call_model_node(state: AgentState) -> dict:
    # Sıra önemli: sabit talimat → değişken bağlam → sohbet. Önek önbelleği ilk kısmı tutar.
    baglam = _baglam_mesaji(state)
    # Son insan mesajı = şimdiki soru (oturum hafızası açıkken öncesinde eski turlar var).
    soru = next((m.content for m in reversed(state["messages"]) if m.type == "human"), "")
    niyet = arac_kumesi(soru, set(TOOLS_BY_NAME))      # None = yönlendirici niyet bulamadı
    kume = _rol_kumesi(niyet)
    mesajlar = ([_SABIT_SISTEM] + ([baglam] if baglam else []) + state["messages"]
                + ([_KISA_CEVAP] if state["messages"] and state["messages"][-1].type == "tool" else []))
    cevap: AIMessage = await llm_with_tools(frozenset(kume) if kume else None).ainvoke(mesajlar)

    # Korkuluk: niyeti belli bir soruda (yönlendirici küme buldu) model bu turda hiç araç
    # çağırmadan GERİ SORU yazdıysa ("Hangi işletmeye bakmamı istersin?"), aynı turu bir kez
    # araç ZORUNLU tekrar et. Talimattaki "geri soru sorma" kuralı altın sette K06'da tutmadı.
    # Yalnız bu durumda ek bir LLM çağrısı olur; akışta ilk metin `sifirla` ile silinir.
    # Konumsuz "yakınımda" sorusunda semt sormak DOĞRU davranış: zorlanırsa model rastgele
    # bir ilçe seçiyordu (altın set K02 → Kadıköy). Orada korkuluk devreye girmez.
    konum_lazim = (bool(_YAKIN.search(soru.casefold()))
                   and not (state.get("user_location") or {}).get("latitude"))
    if niyet and kume and not konum_lazim and _geri_soru_mu(cevap, state["messages"]):
        cevap = await _zorunlu_arac(frozenset(kume)).ainvoke(mesajlar + [_GERI_SORU_YOK])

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

        if tip in _KART_TIPLERI and veri:
            # Chef v2 kartları (taslak, özet, plan…) tek başına bir cevaptır: birikeni ezer.
            # Önceden bu tipler burada hiç tanınmıyordu ve kart istemciye ULAŞMIYORDU (telefon testi).
            son = {"type": tip, "data": veri}
            birikmis, birikmis_tip = [], None
        elif tip in ("comparison_food", "comparison_business"):
            # Karşılaştırma SON ADIMDIR; birikeni ezer.
            son = {"type": tip, "data": veri}
            birikmis, birikmis_tip = [], None
        elif son.get("type") in _KART_TIPLERI:
            pass    # Chef kartı (ör. işletme özeti) zaten hazır: sonraki düz liste onu ezmesin
        elif tip in ("food_list", "business_list", "category_list", "city_list") and veri:
            if birikmis_tip == tip:
                birikmis.extend(veri)
            else:
                birikmis, birikmis_tip = list(veri), tip
            son = {"type": tip, "data": birikmis}
        # Kartın ek alanı (ör. çekiliş kartının `kuponlar` listesi) son yanıta taşınır.
        if sonuc.get("kuponlar"):
            son["kuponlar"] = sonuc["kuponlar"]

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


# Kapsam dışı işareti: model cevabın başına yazar, istemciye hiç gitmez (akışta da süzülür).
KAPSAM_ISARETI = "[KAPSAM_DISI]"
# Boş sonuç ekranı yalnız liste dönen araçlarda anlamlı (profil gibi tekil cevaplar hariç).
_LISTE_TIPLERI = {"category_list", "food_list", "business_list", "city_list"}


def _isareti_ayikla(metin: str) -> "tuple[str, bool]":
    m = (metin or "").lstrip()
    if m.startswith(KAPSAM_ISARETI):
        return m[len(KAPSAM_ISARETI):].lstrip(), True
    return metin, False


_MD_GORSEL = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_BAGLANTI = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_MADDE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.MULTILINE)
_MD_BASLIK = re.compile(r"^\s*#+\s*", re.MULTILINE)


def _sade_metin(metin: str) -> str:
    """Mobil metni düz yazı olarak çizer: model kuralı çiğneyip markdown yazarsa (`**ad**`,
    `- madde`, görsel bağlantısı) ekranda ham işaretler görünüyordu. Liste satırları tek
    paragrafa birleşir; içerik değişmez, yalnız biçim işaretleri atılır."""
    if not metin:
        return metin
    m = _MD_GORSEL.sub("", metin)
    m = _MD_BAGLANTI.sub(r"\1", m)
    m = m.replace("**", "").replace("__", "")
    m = _MD_BASLIK.sub("", m)
    m = _MD_MADDE.sub("", m)
    satirlar = [s.strip() for s in m.splitlines() if s.strip()]
    return re.sub(r"\s{2,}", " ", " ".join(satirlar)).strip()


def _son_cevap(durum: dict) -> FinalResponse:
    """Graph çıktısından son cevap. Metin yoksa (ör. tool turu sınırı doldu) yedek cümle."""
    cevap = dict(durum.get("final_response") or {"type": "text", "text": "Bir sorun oluştu."})
    cevap["text"], kapsam_disi = _isareti_ayikla(cevap.get("text") or "")
    cevap["text"] = _sade_metin(cevap["text"])
    if kapsam_disi:
        cevap["durum"] = "kapsam_disi"
    elif durum.get("used_tools") and cevap.get("type") in _LISTE_TIPLERI and not cevap.get("data"):
        cevap["durum"] = "bos"
    if not (cevap.get("text") or "").strip():
        cevap["text"] = ("Bulduklarım aşağıda." if cevap.get("data")
                         else "Bu konuda elimde bilgi yok.")
    cevap.setdefault("type", "text")
    cevap["used_tools"] = durum.get("used_tools", [])
    return cevap


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------
def _kur():
    g = StateGraph(AgentState)
    g.add_node("rag_check", rag_check_node)
    g.add_node("model", call_model_node)
    g.add_node("tools", call_tool_node)

    g.add_edge(START, "rag_check")
    g.add_edge("rag_check", "model")
    g.add_conditional_edges("model", should_continue_edge,
                            {"continue": "tools", "end": END})
    g.add_edge("tools", "model")
    return g.compile()


graph = _kur()


async def sor(soru: str, konum: "dict | None" = None, gecmis: "list | None" = None) -> FinalResponse:
    """Dışarıya açılan tek giriş: soru → yapısal cevap.

    Router bunu çağırır; graph'ın iç detayları dışarı sızmaz.
    """
    from langchain_core.messages import HumanMessage

    saglayici.soru_basladi()
    sonuc = await graph.ainvoke({
        "messages": list(gecmis or []) + [HumanMessage(content=soru)],
        "final_response": None,
        "used_tools": [],
        "rag_context": None,
        "user_location": konum,
        "tool_turu": 0,
    })
    await saglayici.soru_bitti()
    return _son_cevap(sonuc)


# Metin üreten düğüm: kullanıcıya akan token'lar YALNIZCA buradan gelir.
# (2026-10-09: response_generator kaldırıldı — modelin son turu cevabı zaten yazıyordu,
# ikinci bir LLM turu ~1,7 sn ekliyordu; hafiza/chef-v2.md §16.)
_METIN_DUGUMLERI = {"model"}


async def sor_akis(soru: str, konum: "dict | None" = None, gecmis: "list | None" = None):
    """`sor`'un akışlı (SSE) karşılığı: aynı graph, olaylar geldikçe yield edilir.

    Olaylar (router bunları SSE `event:` adına çevirir):
      ("durum",  {"asama": "arac", "tool": ad})  → tool çalışmaya başladı
      ("sifirla", {})                            → o ana kadar akan metni sil
      ("token",  {"t": parca})                   → cevap metninin bir parçası
      ("sonuc",  FinalResponse)                  → son yapısal cevap (kartlar + tam metin)

    ⚠️ "sifirla" neden var: model nadiren tool çağrısıyla BİRLİKTE metin de yazıyor
    ("Bakıyorum…"). O metin istemciye akmış olur, ama asıl cevap tool sonrasında
    modelin son turundan gelir. İstemci iki metni art arda yapıştırmasın diye
    tool turu başlarken ekranı temizletiyoruz. Tam metin zaten "sonuc"ta tekrar gelir;
    istemci akış yarıda kalsa bile son hâli ondan kurar.

    Tool veri döndürdüyse istemciye bir kez "yaziyor" durumu gider (kartlar hazır, metin geliyor).
    """
    from langchain_core.messages import HumanMessage

    girdi = {
        # gecmis: oturum hafızasından önceki turlar (oturum.mesajlara_cevir) — yeni sorudan önce.
        "messages": list(gecmis or []) + [HumanMessage(content=soru)],
        "final_response": None,
        "used_tools": [],
        "rag_context": None,
        "user_location": konum,
        "tool_turu": 0,
    }
    son_durum: dict = {}
    metin_dugumu: "str | None" = None   # en son hangi düğümün metni aktı
    # Kapsam işareti süzgeci: metnin başı işaretin öneki olduğu sürece tutulur, sonra
    # işaret atılıp gerisi akar. Her yeni metin akışında (sifirla sonrası) baştan başlar.
    tampon, isaret_cozuldu = "", False
    veri_var = False                    # tool kart verisi döndürdü → "yaziyor" bir kez gönderilir

    # Ölçüm (settings.olcum): düğüm başına toplam süre ve LLM çağrılarının token sayısı.
    import time as _time
    olcum = {"dugum_ms": {}, "llm_cagrisi": 0, "token": {"giris": 0, "cikis": 0, "onbellek": 0}}
    baslangic: dict = {}

    # İlk geri bildirim hemen: istemci "Tadım düşünüyor" gösterir (ölçüm: ilk araç olayı
    # ~3,7 sn sonra geliyordu). Eski istemci bilinmeyen `asama`yı "yazıyor" gibi ele alır.
    yield "durum", {"asama": "dusunuyor", "tool": None}

    saglayici.soru_basladi()
    async for olay in graph.astream_events(girdi, version="v2"):
        tur = olay["event"]
        dugum = (olay.get("metadata") or {}).get("langgraph_node")

        if settings.olcum:
            ad = olay.get("name")
            if tur == "on_chain_start" and ad == dugum and dugum:
                baslangic[olay["run_id"]] = _time.perf_counter()
            elif tur == "on_chain_end" and olay["run_id"] in baslangic:
                ms = (_time.perf_counter() - baslangic.pop(olay["run_id"])) * 1000
                olcum["dugum_ms"][ad] = round(olcum["dugum_ms"].get(ad, 0) + ms)
            elif tur == "on_chat_model_end":
                olcum["llm_cagrisi"] += 1
                kul = getattr(olay["data"].get("output"), "usage_metadata", None) or {}
                olcum["token"]["giris"] += kul.get("input_tokens", 0)
                olcum["token"]["cikis"] += kul.get("output_tokens", 0)
                olcum["token"]["onbellek"] += (kul.get("input_token_details") or {}).get("cache_read", 0)

        if tur == "on_chat_model_stream" and dugum in _METIN_DUGUMLERI:
            parca = saglayici.metin(getattr(olay["data"].get("chunk"), "content", ""))   # Gemini: parça listesi
            if isinstance(parca, str) and parca:
                # Başka bir düğümün metni akmışsa önce onu sildir (iki metin yapışmasın).
                if metin_dugumu is not None and metin_dugumu != dugum:
                    yield "sifirla", {}
                    tampon, isaret_cozuldu = "", False
                metin_dugumu = dugum
                if not isaret_cozuldu:
                    tampon += parca
                    if KAPSAM_ISARETI.startswith(tampon.lstrip()):
                        continue                      # işaretin başı olabilir: bekle
                    parca, _ = _isareti_ayikla(tampon)
                    tampon, isaret_cozuldu = "", True
                    if not parca:
                        continue
                yield "token", {"t": parca}

        elif tur == "on_tool_start":
            yield "durum", {"asama": "arac", "tool": olay.get("name")}

        elif tur == "on_chain_start" and olay.get("name") == "tools" and dugum == "tools":
            if metin_dugumu is not None:
                metin_dugumu = None
                yield "sifirla", {}
            tampon, isaret_cozuldu = "", False

        elif tur == "on_chain_end" and olay.get("name") == "tools" and dugum == "tools":
            cikti = olay["data"].get("output")
            if isinstance(cikti, dict) and (cikti.get("final_response") or {}).get("data"):
                if not veri_var:
                    yield "durum", {"asama": "yaziyor", "tool": None}
                veri_var = True

        elif tur == "on_chain_end" and olay.get("name") == "LangGraph":
            # Kök graph'ın bitişi: çıktı tüm state'tir.
            cikti = olay["data"].get("output")
            if isinstance(cikti, dict):
                son_durum = cikti

    await saglayici.soru_bitti()
    yield "sonuc", _son_cevap(son_durum)
    if settings.olcum:
        yield "olcum", olcum
