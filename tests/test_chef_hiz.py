"""Chef v2 hız fazı (hafiza/chef-v2.md §15-16): araç önbelleği ve sabit sistem mesajı."""

from services.chatbot import graph as agent
from services.chatbot.config import settings
from services.chatbot.repository import onbellek


def test_anahtar_kararli_ve_parametre_sirasindan_bagimsiz():
    a = onbellek.anahtar("/menu-api/internal/foods", {"sort": "cheapest", "limit": 5})
    b = onbellek.anahtar("/menu-api/internal/foods", {"limit": 5, "sort": "cheapest"})
    c = onbellek.anahtar("/menu-api/internal/foods", {"limit": 6, "sort": "cheapest"})
    assert a == b != c
    assert a.startswith("chef:arac:")


def test_sureler_karara_uygun():
    assert onbellek.sure("/menu-api/internal/users/u1/recommendations", {}) == 60
    assert onbellek.sure("/business-api/internal/businesses/nearby", {"lat": 1}) == 120
    assert onbellek.sure("/business-api/internal/businesses", {"ids": "a,b"}) == 300
    assert onbellek.sure("/menu-api/internal/foods", {"sort": "top_rated"}) == 600


async def test_onbellek_isabeti_ic_uca_ikinci_kez_gitmez(monkeypatch):
    depo = {}

    async def get_json(k):
        return depo.get(k)

    async def set_json(k, v, ttl):
        depo[k] = v

    monkeypatch.setattr(onbellek.cache, "get_json", get_json)
    monkeypatch.setattr(onbellek.cache, "set_json", set_json)
    monkeypatch.setattr(settings, "arac_onbellek", True)
    cagri = 0

    async def cagir():
        nonlocal cagri
        cagri += 1
        return [{"food_name": "Adana"}]

    for _ in range(3):
        assert await onbellek.onbellekli("/x", {"sort": "cheapest"}, cagir) == [{"food_name": "Adana"}]
    assert cagri == 1


async def test_rastgele_cagri_onbellege_girmez(monkeypatch):
    yazilan = []

    async def get_json(k):
        return None

    async def set_json(k, v, ttl):
        yazilan.append(k)

    monkeypatch.setattr(onbellek.cache, "get_json", get_json)
    monkeypatch.setattr(onbellek.cache, "set_json", set_json)
    monkeypatch.setattr(settings, "arac_onbellek", True)

    async def cagir():
        return []

    await onbellek.onbellekli("/x", {"sort": "random"}, cagir)
    await onbellek.onbellekli("/y", {"siralama": "rastgele"}, cagir)
    # Öneri de girmez: "bana göre değil" bir sonraki soruda hemen yansımalı (§18).
    await onbellek.onbellekli("/menu-api/internal/users/u1/recommendations", {"limit": 5}, cagir)
    assert yazilan == []


def test_sabit_sistem_mesaji_konum_ve_ragdan_etkilenmez():
    """Önek önbelleği için ilk mesaj her istekte birebir aynı olmalı."""
    d1 = {"rag_context": None, "user_location": None}
    d2 = {"rag_context": "not", "user_location": {"latitude": 38.4, "longitude": 27.1}}
    assert "latitude=38.4" in agent._baglam_mesaji(d2).content
    assert "BİLGİ NOTLARI" in agent._baglam_mesaji(d2).content
    assert "latitude" not in agent._SABIT_SISTEM.content
    assert agent._baglam_mesaji(d1).content != agent._baglam_mesaji(d2).content


def test_graphta_response_generator_yok():
    assert "response_generator" not in agent.graph.get_graph().nodes


def test_yonlendirici_niyet_ve_guvenlik_agi():
    from services.chatbot.tools import TOOLS_BY_NAME
    from services.chatbot.yonlendirici import TEMEL, arac_kumesi

    tum = set(TOOLS_BY_NAME)
    assert TEMEL <= tum, "temel araç adları gerçek araçlarla eşleşmeli"
    kume = arac_kumesi("Kordon Lezzet ile Konya Sofrası'nı karşılaştır.", tum)
    assert "compare_businesses" in kume and len(kume) < len(tum)
    assert "recommend_for_me" in arac_kumesi("Bana özel bir şey öner.", tum)
    assert "get_random_foods" in arac_kumesi("Kararsızım, rastgele bir yemek öner.", tum)
    # Tanınmayan soru → None (tüm araçlar bağlanır; bugünkü davranış korunur).
    assert arac_kumesi("Merhaba, nasılsın?", tum) is None


def test_yonlendirici_kumelerindeki_tum_adlar_gercek_arac():
    from services.chatbot.tools import TOOLS_BY_NAME
    from services.chatbot.yonlendirici import NIYETLER

    for ad, _, araclar in NIYETLER:
        assert araclar <= set(TOOLS_BY_NAME), f"{ad}: bilinmeyen araç {araclar - set(TOOLS_BY_NAME)}"


async def test_arac_sonrasi_kisa_cevap_hatirlatmasi_sonda_ve_statee_girmez(monkeypatch):
    """Hatırlatma yalnız araç sonucundan sonra, listenin SONUNDA (önek önbelleği bozulmaz)
    ve state'e yazılmaz (oturum geçmişine girmez)."""
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    gorulen = []

    class SahteModel:
        async def ainvoke(self, mesajlar):
            gorulen.append(mesajlar)
            return AIMessage(content="Kısa cevap.")

    monkeypatch.setattr(agent, "llm_with_tools", lambda kume=None: SahteModel())
    soru = HumanMessage(content="en ucuz yemek")
    cagri = AIMessage(content="", tool_calls=[{"name": "get_cheapest_foods", "args": {}, "id": "c1"}])
    durum = {"rag_context": None, "user_location": None,
             "messages": [soru, cagri, ToolMessage(content="[]", tool_call_id="c1")]}

    sonuc = await agent.call_model_node(durum)
    assert gorulen[0][0] is agent._SABIT_SISTEM
    assert gorulen[0][-1] is agent._KISA_CEVAP
    assert agent._KISA_CEVAP not in sonuc["messages"]

    await agent.call_model_node({**durum, "messages": [soru]})
    assert agent._KISA_CEVAP not in gorulen[1], "araç yokken hatırlatma eklenmemeli"


def test_markdown_yanit_duz_metne_cevrilir():
    """Mobil düz metin çizer; model liste/kalın/görsel yazarsa ham işaretler ekranda görünüyordu."""
    m = agent._sade_metin("Yakınındaki yerler:\n\n- **Zaniolo**, açık.\n- [Aspava](http://x) iyi ![r](http://y)")
    assert m == "Yakınındaki yerler: Zaniolo, açık. Aspava iyi"
    assert agent._sade_metin("Kordon Lezzet 4,3 yıldız.") == "Kordon Lezzet 4,3 yıldız."


def test_yonlendirici_turkce_harfsiz_yazimi_tanir():
    from services.chatbot.yonlendirici import niyetler

    assert "konum" in niyetler("yakinimda nereye gidebilirim")
    assert "yorum" in niyetler("sikayet var mi")
    assert "yemek_fiyat" in niyetler("en ucuz yemek hangisi")


def test_yorum_sorusunda_kimlik_araci_yok():
    """I02: get_business_labels adı kendisi çözer; kimlik aracı kalınca bir tur kayboluyordu."""
    from services.chatbot.tools import TOOLS_BY_NAME
    from services.chatbot.yonlendirici import arac_kumesi

    kume = arac_kumesi("Kordon Lezzet hakkında yorumlar ne diyor?", set(TOOLS_BY_NAME))
    assert "get_business_labels" in kume and "get_business_id_by_name" not in kume


async def test_geri_soru_yazarsa_arac_zorunlu_tekrar(monkeypatch):
    """K06: niyeti belli soruda model araç çağırmadan "Hangi işletme?" diye sorarsa tur bir kez
    araç zorunlu tekrarlanır; araç sonucu gelmiş turda ya da niyetsiz soruda tekrar YOK."""
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    cagrilar = []

    class Sahte:
        def __init__(self, ad, cevap):
            self.ad, self.cevap = ad, cevap

        async def ainvoke(self, mesajlar):
            cagrilar.append(self.ad)
            return self.cevap

    soru_soran = Sahte("normal", AIMessage(content="Hangi şehirde arıyorsun? Böylece yardımcı olabilirim."))
    arac_cagiran = Sahte("zorunlu", AIMessage(content="", tool_calls=[
        {"name": "get_cheapest_foods", "args": {}, "id": "z1"}]))
    monkeypatch.setattr(agent, "llm_with_tools", lambda kume=None: soru_soran)
    monkeypatch.setattr(agent, "_zorunlu_arac", lambda kume: arac_cagiran)
    durum = {"rag_context": None, "user_location": None,
             "messages": [HumanMessage(content="En ucuz yemek hangisi?")]}

    sonuc = await agent.call_model_node(durum)
    assert cagrilar == ["normal", "zorunlu"]
    assert sonuc["messages"][0].tool_calls

    cagrilar.clear()                     # soru işaretsiz geri soru da yakalanır
    soru_soran.cevap = AIMessage(content="Hangi işletmede aradığını belirtirsen yardımcı olabilirim.")
    await agent.call_model_node({**durum, "messages": [HumanMessage(content="100 ile 200 TL arasındaki yemekler")]})
    assert cagrilar == ["normal", "zorunlu"]

    cagrilar.clear()                     # niyetsiz soru: dokunma
    await agent.call_model_node({**durum, "messages": [HumanMessage(content="merhaba nasılsın")]})
    assert cagrilar == ["normal"]

    cagrilar.clear()                     # konumsuz "yakınımda": semt sorması doğru, dokunma
    await agent.call_model_node({**durum, "messages": [HumanMessage(content="Yakınımda ne var?")]})
    assert cagrilar == ["normal"]

    cagrilar.clear()                     # araç sonucu gelmiş tur: dokunma
    cagri = AIMessage(content="", tool_calls=[{"name": "get_cheapest_foods", "args": {}, "id": "c1"}])
    await agent.call_model_node({**durum, "messages": [
        HumanMessage(content="En ucuz yemek hangisi?"), cagri, ToolMessage(content="[]", tool_call_id="c1")]})
    assert cagrilar == ["normal"]


def test_konum_niyeti_kesmesiz_ve_il_adiyla_taninir():
    """Telefon testi: "Izmir Konak ta" konum sayılmadı, ilçe aracı bağlanmadı ve model başka
    illerdeki yerleri Konak'ta diye sundu. İl kökü kelime başında tek başına eşleşmemeli
    ("kars" ≠ "karsilastir")."""
    from services.chatbot.yonlendirici import niyetler
    for soru in ("Izmir Konak ta ne yesem", "konakta ne yesem", "Ankarada ne yenir", "izmirde kebap"):
        assert "konum" in niyetler(soru), soru
    assert "konum" not in niyetler("lahmacun ile kofteyi karsilastir")
