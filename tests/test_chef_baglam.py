"""
Chef v2 bağlamı (Faz 13.5 · hafiza/chef-v2.md §24): akşam planı, bağlamsal/bildirimden açılış,
"Tadım'a sor" işletme kapsamı.
"""

from uuid import uuid4

import pytest

from services.chatbot.tools import TOOLS_BY_NAME
from services.chatbot.tools import plan_tools as p

ANA_BID, TATLI_BID = str(uuid4()), str(uuid4())


@pytest.fixture
def sahte_yakin(monkeypatch):
    async def nearby(client, lat, lng, r, k):
        return [{"business_id": ANA_BID, "business_name": "Kordon", "distance_m": 120, "open_now": True},
                {"business_id": TATLI_BID, "business_name": "Tatlıcı", "distance_m": 300, "open_now": True}]

    menuler = {
        ANA_BID: [{"menu_id": "m1", "business_id": ANA_BID, "food_name": "İskender", "category_ids": [6],
                   "average_star": 4.6, "count_star": 30},
                  {"menu_id": "m2", "business_id": ANA_BID, "food_name": "Künefe", "category_ids": [11],
                   "average_star": 4.9, "count_star": 10}],
        TATLI_BID: [{"menu_id": "m3", "business_id": TATLI_BID, "food_name": "Şekerpare", "category_ids": [20],
                     "average_star": 4.5, "count_star": 12}],
    }

    async def list_foods(client, **kw):
        return menuler[str(kw["business_ids"][0])]

    monkeypatch.setattr(p.business_repo, "nearby", nearby)
    monkeypatch.setattr(p.menu_repo, "list_foods", list_foods)


async def test_aksam_plani_yemek_sonra_farkli_isletmede_tatli(sahte_yakin):
    """Künefe daha yüksek puanlı ama ana yemekle AYNI işletmede: rota hissi için farklı işletme seçilir."""
    r = await p.get_evening_plan.ainvoke({"lat": 38.42, "lng": 27.14})
    assert r["type"] == "aksam_plani"
    assert [(d["rol"], d["food_name"]) for d in r["data"]] == [("yemek", "İskender"), ("tatli", "Şekerpare")]
    assert r["data"][1]["business_name"] == "Tatlıcı" and r["data"][1]["distance_m"] == 300


async def test_aksam_plani_yakinda_yer_yoksa(monkeypatch):
    async def bos_liste(*a, **k):
        return []
    monkeypatch.setattr(p.business_repo, "nearby", bos_liste)
    r = await p.get_evening_plan.ainvoke({"lat": 38.42, "lng": 27.14})
    assert r["count"] == 0 and "3 km" in r["note"]


def test_plan_araci_kayitli_ve_yonlendirici_tanir():
    from services.chatbot.yonlendirici import arac_kumesi
    assert "get_evening_plan" in TOOLS_BY_NAME
    assert "get_evening_plan" in arac_kumesi("bu akşam için bir plan yap, yemekten sonra tatlı", set(TOOLS_BY_NAME))


async def test_acilis_bildirim_kaynagi(chatbot_client, auth_header):
    r = await chatbot_client.get("/chatbot/acilis?kaynak=cekilis", headers=auth_header(uuid4()))
    assert r.status_code == 200
    assert "Çekiliş" in r.json()["cipler"][0]


async def test_acilis_saat_ve_konumsuz(chatbot_client, auth_header):
    j = (await chatbot_client.get("/chatbot/acilis", headers=auth_header(uuid4()))).json()
    assert j["ogun"] in ("kahvaltı", "öğle", "akşam", "gece") and j["selam"]
    assert j["alt"] is None and len(j["cipler"]) >= 2


async def test_acilis_tokensiz_401(chatbot_client):
    assert (await chatbot_client.get("/chatbot/acilis")).status_code == 401


async def test_tadima_sor_kapsami_gecmise_eklenir(chatbot_client, auth_header, monkeypatch):
    from services.chatbot import graph as agent
    from services.chatbot.routers import chatbot as r
    kayit = {}

    async def sahte(soru, konum=None, gecmis=None):
        kayit["gecmis"] = gecmis
        return {"type": "text", "text": "ok"}

    async def by_ids(client, ids):
        return [{"business_name": "Kordon Lezzet"}]

    monkeypatch.setattr(agent, "sor", sahte)
    monkeypatch.setattr(r, "_kapsamli", r._kapsamli)
    from services.chatbot.repository import business_repo
    monkeypatch.setattr(business_repo, "by_ids", by_ids)
    bid = uuid4()
    await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "en iyi tatlıları", "isletme_id": str(bid)},
                              headers=auth_header(uuid4()))
    ilk = kayit["gecmis"][0].content
    assert "KAPSAM" in ilk and "Kordon Lezzet" in ilk and str(bid) in ilk


async def test_kart_tipleri_son_yanita_tasinir(monkeypatch):
    """Telefon testinde yakalandı: graph yalnız eski liste tiplerini taşıyordu, Chef v2 kartları
    (rezervasyon taslağı, akşam planı, işletme özeti…) istemciye hiç ulaşmıyordu."""
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from services.chatbot import graph as agent
    from services.chatbot.tools import TOOLS_BY_NAME

    for tip in sorted(agent._KART_TIPLERI):
        @tool
        async def sahte_kart() -> dict:
            """sahte"""
            return {"type": tip, "data": [{"x": 1}], "count": 1}

        monkeypatch.setitem(TOOLS_BY_NAME, "sahte_kart", sahte_kart)
        durum = {"messages": [AIMessage(content="", tool_calls=[{"name": "sahte_kart", "args": {}, "id": "k1"}])],
                 "final_response": None, "used_tools": [], "tool_turu": 0}
        cikti = await agent.call_tool_node(durum)
        assert cikti["final_response"]["type"] == tip, tip
        assert cikti["final_response"]["data"] == [{"x": 1}]


def test_aksam_plani_niyeti_cekimli_yazimi_tanir():
    from services.chatbot.yonlendirici import niyetler
    assert "plan" in niyetler("bu akşam için yemek ve tatlı planı yap")


async def test_kart_sonraki_duz_listeyle_ezilmez(monkeypatch):
    """İşletme Chef'i: özet kartından sonra model yakındakileri de çağırınca liste kartı eziyordu."""
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from services.chatbot import graph as agent
    from services.chatbot.tools import TOOLS_BY_NAME

    @tool
    async def ozet() -> dict:
        """sahte"""
        return {"type": "isletme_ozet", "data": [{"ok": 1}], "count": 1}

    @tool
    async def liste() -> dict:
        """sahte"""
        return {"type": "business_list", "data": [{"b": 1}], "count": 1}

    monkeypatch.setitem(TOOLS_BY_NAME, "ozet", ozet)
    monkeypatch.setitem(TOOLS_BY_NAME, "liste", liste)
    cagri = AIMessage(content="", tool_calls=[{"name": "ozet", "args": {}, "id": "a"}, {"name": "liste", "args": {}, "id": "b"}])
    cikti = await agent.call_tool_node({"messages": [cagri], "final_response": None, "used_tools": [], "tool_turu": 0})
    assert cikti["final_response"]["type"] == "isletme_ozet"


async def test_aksam_plani_acik_yeri_onceler(sahte_yakin, monkeypatch):
    from services.chatbot.tools import plan_tools as p2
    orijinal = p2.business_repo.nearby

    async def nearby(client, lat, lng, r, k):
        satirlar = await orijinal(client, lat, lng, r, k)
        satirlar[0] = {**satirlar[0], "open_now": False}     # ana yemekçi kapalı
        return satirlar
    monkeypatch.setattr(p2.business_repo, "nearby", nearby)
    r = await p2.get_evening_plan.ainvoke({"lat": 38.42, "lng": 27.14})
    assert all(d["open_now"] for d in r["data"])
