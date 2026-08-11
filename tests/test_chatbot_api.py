"""
Chatbot HTTP uçları + graph'ın tool düğümü — OpenAI'ye ÇIKILMAZ.

`agent.sor` yamalanır: burada sınanan şey modelin ne cevap verdiği değil, ucun
sözleşmesi — yetki, doğrulama, hata kodları ve yanıt biçimi. Model davranışı
paralı ve kararsız olduğu için otomatik teste konmaz.

Tool düğümü testleri OpenAI gerektirmez: o düğüm modelin çağrı listesini alıp
tool'ları çalıştırır; LLM'in kendisi işin içinde değildir.
"""

import io

import pytest

SUB = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def sahte_agent(monkeypatch):
    """agent.sor'u yamalar; çağrının hangi argümanlarla geldiğini de kaydeder."""
    from services.chatbot import graph as agent

    kayit = {}

    async def sahte(soru, konum=None):
        kayit["soru"] = soru
        kayit["konum"] = konum
        return {"type": "food_list", "text": "iki yemek buldum",
                "data": [{"food_name": "Adana Kebap"}], "used_tools": ["get_cheapest_foods"]}

    monkeypatch.setattr(agent, "sor", sahte)
    return kayit


# ---------------------------------------------------------------------------
# Yetki
# ---------------------------------------------------------------------------
async def test_tokensiz_istek_401(chatbot_client):
    resp = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "merhaba"})
    assert resp.status_code == 401


async def test_gecersiz_token_401(chatbot_client):
    resp = await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": "merhaba"},
        headers={"Authorization": "Bearer uydurma"},
    )
    assert resp.status_code == 401


async def test_transcribe_tokensiz_401(chatbot_client):
    resp = await chatbot_client.post(
        "/chatbot/transcribe", files={"file": ("ses.m4a", b"x", "audio/m4a")}
    )
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# send_prompt
# ---------------------------------------------------------------------------
async def test_gecerli_istek_yapisal_yanit_doner(chatbot_client, auth_header, sahte_agent):
    resp = await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": "en ucuz yemek"},
        headers=auth_header(SUB),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "food_list"          # mobil buna göre kart çizer
    assert body["text"] == "iki yemek buldum"
    assert len(body["data"]) == 1
    assert body["used_tools"] == ["get_cheapest_foods"]


async def test_bos_prompt_422(chatbot_client, auth_header):
    resp = await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": ""}, headers=auth_header(SUB)
    )
    assert resp.status_code == 422


async def test_cok_uzun_prompt_422(chatbot_client, auth_header):
    resp = await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": "a" * 2001}, headers=auth_header(SUB)
    )
    assert resp.status_code == 422


async def test_konum_gonderilirse_akisa_gecer(chatbot_client, auth_header, sahte_agent):
    """'Yakınımdakiler' bu sayede çalışıyor: konum istekten gelir, modele verilir."""
    await chatbot_client.post(
        "/chatbot/send_prompt",
        json={"prompt": "yakınımda ne var", "latitude": 39.92, "longitude": 32.85},
        headers=auth_header(SUB),
    )

    assert sahte_agent["konum"] == {"latitude": 39.92, "longitude": 32.85}


async def test_konum_yoksa_none_gecer(chatbot_client, auth_header, sahte_agent):
    await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": "merhaba"}, headers=auth_header(SUB)
    )
    assert sahte_agent["konum"] is None


async def test_gecersiz_koordinat_422(chatbot_client, auth_header):
    resp = await chatbot_client.post(
        "/chatbot/send_prompt",
        json={"prompt": "x", "latitude": 999, "longitude": 32.85},
        headers=auth_header(SUB),
    )
    assert resp.status_code == 422


async def test_akis_patlarsa_502(chatbot_client, auth_header, monkeypatch):
    """OpenAI/akış hatası kullanıcıya 500 yığın izi olarak sızmamalı."""
    from services.chatbot import graph as agent

    async def patla(soru, konum=None):
        raise RuntimeError("openai erisilemez")

    monkeypatch.setattr(agent, "sor", patla)

    resp = await chatbot_client.post(
        "/chatbot/send_prompt", json={"prompt": "x"}, headers=auth_header(SUB)
    )
    # RuntimeError = yapılandırma hatası → 503 (isteğin suçu yok)
    assert resp.status_code == 503


# ---------------------------------------------------------------------------
# transcribe
# ---------------------------------------------------------------------------
async def test_desteklenmeyen_ses_bicimi_415(chatbot_client, auth_header):
    resp = await chatbot_client.post(
        "/chatbot/transcribe",
        files={"file": ("belge.pdf", b"%PDF-1.4", "application/pdf")},
        headers=auth_header(SUB),
    )
    assert resp.status_code == 415


async def test_bos_ses_dosyasi_400(chatbot_client, auth_header):
    resp = await chatbot_client.post(
        "/chatbot/transcribe",
        files={"file": ("ses.m4a", b"", "audio/m4a")},
        headers=auth_header(SUB),
    )
    assert resp.status_code == 400


async def test_cok_buyuk_ses_413(chatbot_client, auth_header):
    """Sınır uçta kontrol edilir; OpenAI'ye büyük dosya hiç gitmez (maliyet)."""
    buyuk = io.BytesIO(b"0" * (11 * 1024 * 1024))
    resp = await chatbot_client.post(
        "/chatbot/transcribe",
        files={"file": ("ses.m4a", buyuk, "audio/m4a")},
        headers=auth_header(SUB),
    )
    assert resp.status_code == 413


# ---------------------------------------------------------------------------
# Graph — tool düğümü (LLM'siz)
# ---------------------------------------------------------------------------
class SahteCagri(dict):
    """Modelin ürettiği tool çağrısını taklit eder."""


def _mesaj(cagrilar):
    class Mesaj:
        tool_calls = cagrilar
    return Mesaj()


async def test_tool_dugumu_ayni_tipteki_sonuclari_birlestirir(chatbot_veri):
    """İki işletmenin yemekleri TEK listede toplanmalı — mobil tek kart listesi çizer."""
    from services.chatbot.graph import call_tool_node

    durum = {
        "messages": [_mesaj([
            {"name": "get_foods_by_business", "id": "1",
             "args": {"business_ids": ["aaaaaaaa-0000-0000-0000-000000000001"]}},
            {"name": "get_foods_by_business", "id": "2",
             "args": {"business_ids": ["aaaaaaaa-0000-0000-0000-000000000002"]}},
        ])],
        "final_response": None, "used_tools": [], "tool_turu": 0,
    }

    sonuc = await call_tool_node(durum)

    assert sonuc["final_response"]["type"] == "food_list"
    assert len(sonuc["final_response"]["data"]) == 3     # 2 + 1 birleşti
    assert sonuc["used_tools"] == ["get_foods_by_business"] * 2


async def test_karsilastirma_birikeni_ezer(chatbot_veri):
    """compare_* SON ADIMDIR: önceki listeyi değil, karşılaştırmayı göstermeliyiz."""
    from services.chatbot.graph import call_tool_node

    durum = {
        "messages": [_mesaj([
            {"name": "get_cheapest_foods", "id": "1", "args": {"k": 3}},
            {"name": "compare_foods", "id": "2",
             "args": {"menu_ids": ["bbbbbbbb-0000-0000-0000-000000000001",
                                    "bbbbbbbb-0000-0000-0000-000000000002"]}},
        ])],
        "final_response": None, "used_tools": [], "tool_turu": 0,
    }

    sonuc = await call_tool_node(durum)

    assert sonuc["final_response"]["type"] == "comparison_food"
    assert len(sonuc["final_response"]["data"]) == 2


async def test_bilinmeyen_tool_akisi_durdurmaz(chatbot_veri):
    """Model uydurma bir tool adı üretirse akış çökmemeli, modele hata dönmeli."""
    from services.chatbot.graph import call_tool_node

    durum = {
        "messages": [_mesaj([{"name": "olmayan_tool", "id": "1", "args": {}}])],
        "final_response": None, "used_tools": [], "tool_turu": 0,
    }

    sonuc = await call_tool_node(durum)

    assert len(sonuc["messages"]) == 1
    assert "Bilinmeyen tool" in sonuc["messages"][0].content


async def test_tool_hatasi_akisi_durdurmaz(chatbot_veri, monkeypatch):
    """Tool içeride patlarsa (ör. DB düştü) akış devam etmeli."""
    from services.chatbot.graph import call_tool_node
    from services.chatbot.tools import TOOLS_BY_NAME

    class PatlayanTool:
        """LangChain tool'u pydantic modeli — üzerine metot yamalanamaz.
        Bu yüzden kayıt defterindeki GİRDİ değiştiriliyor (graph aynı sözlüğü kullanır)."""
        async def ainvoke(self, args):
            raise RuntimeError("veritabani dustu")

    monkeypatch.setitem(TOOLS_BY_NAME, "get_cheapest_foods", PatlayanTool())

    durum = {
        "messages": [_mesaj([{"name": "get_cheapest_foods", "id": "1", "args": {"k": 2}}])],
        "final_response": None, "used_tools": [], "tool_turu": 0,
    }

    sonuc = await call_tool_node(durum)

    assert "Tool çalıştırılamadı" in sonuc["messages"][0].content


async def test_tool_turu_sinirinda_durur():
    """Sonsuz tool döngüsü koruması."""
    from services.chatbot.graph import MAX_TOOL_TURU, should_continue_edge

    durum = {"messages": [_mesaj([{"name": "x", "id": "1", "args": {}}])],
             "tool_turu": MAX_TOOL_TURU}

    assert should_continue_edge(durum) == "end"
