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

    async def sahte(soru, konum=None, gecmis=None):
        kayit["soru"] = soru
        kayit["konum"] = konum
        kayit["gecmis"] = gecmis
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

    async def patla(soru, konum=None, gecmis=None):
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


# ---------------------------------------------------------------------------
# send_prompt/stream — SSE
# ---------------------------------------------------------------------------
def _sse_ayristir(metin: str) -> list[tuple[str, dict]]:
    """`event: x\ndata: {...}\n\n` çerçevelerini (olay, veri) listesine çevirir."""
    import json

    olaylar = []
    for cerceve in metin.strip().split("\n\n"):
        satirlar = dict(s.split(": ", 1) for s in cerceve.splitlines())
        olaylar.append((satirlar["event"], json.loads(satirlar["data"])))
    return olaylar


async def test_stream_tokensiz_401(chatbot_client):
    resp = await chatbot_client.post("/chatbot/send_prompt/stream", json={"prompt": "x"})
    assert resp.status_code == 401


async def test_stream_olay_sirasi_ve_bicimi(chatbot_client, auth_header, monkeypatch):
    from services.chatbot import graph as agent

    async def sahte_akis(soru, konum=None, gecmis=None):
        yield "durum", {"asama": "arac", "tool": "get_cheapest_foods"}
        yield "token", {"t": "iki "}
        yield "token", {"t": "yemek"}
        yield "sonuc", {"type": "food_list", "text": "iki yemek",
                        "data": [{"food_name": "Adana"}], "used_tools": ["get_cheapest_foods"]}

    monkeypatch.setattr(agent, "sor_akis", sahte_akis)

    resp = await chatbot_client.post(
        "/chatbot/send_prompt/stream", json={"prompt": "ucuz"}, headers=auth_header(SUB)
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["x-accel-buffering"] == "no"      # nginx tamponlamasın
    olaylar = _sse_ayristir(resp.text)
    assert [o for o, _ in olaylar] == ["durum", "token", "token", "sonuc", "bitti"]
    assert "".join(v["t"] for o, v in olaylar if o == "token") == "iki yemek"
    sonuc = olaylar[3][1]
    assert sonuc["type"] == "food_list" and sonuc["data"] == [{"food_name": "Adana"}]


async def test_stream_akis_patlarsa_hata_olayi(chatbot_client, auth_header, monkeypatch):
    """Başlık gitmiş olur (200); hata istemciye olay olarak, yığın izi sızmadan ulaşmalı."""
    from services.chatbot import graph as agent

    async def patla(soru, konum=None, gecmis=None):
        yield "token", {"t": "ya"}
        raise ValueError("openai koptu")

    monkeypatch.setattr(agent, "sor_akis", patla)

    resp = await chatbot_client.post(
        "/chatbot/send_prompt/stream", json={"prompt": "x"}, headers=auth_header(SUB)
    )

    olaylar = _sse_ayristir(resp.text)
    assert [o for o, _ in olaylar] == ["token", "hata", "bitti"]
    assert olaylar[1][1]["detail"] == "Asistan yanıt üretemedi."
    assert "openai" not in resp.text


async def test_stream_kimligi_tool_baglamina_koyar(chatbot_client, auth_header, monkeypatch):
    """#14 — akış yanıt aşamasında çalışsa da tool'lar soranın kimliğini görmeli."""
    from services.chatbot import graph as agent
    from services.chatbot import kimlik

    async def kim_soruyor(soru, konum=None, gecmis=None):
        yield "sonuc", {"type": "text", "text": kimlik.kim()}

    monkeypatch.setattr(agent, "sor_akis", kim_soruyor)

    resp = await chatbot_client.post(
        "/chatbot/send_prompt/stream", json={"prompt": "x"}, headers=auth_header(SUB)
    )

    assert _sse_ayristir(resp.text)[0][1]["text"] == SUB


async def test_sor_akis_graphtan_token_sifirla_ve_sonuc_uretir(monkeypatch):
    """Gerçek graph, sahte LLM: model önce metin + tool çağrısı üretir, tool sonrası son
    turunda cevabı yazar. İstemci ilk metni silmeli (sifirla); son turun metni akmalı ve
    sonuçta aynen yer almalı (2026-10-09: response_generator kaldırıldı)."""
    from langchain_core.language_models import BaseChatModel
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage, AIMessageChunk
    from langchain_core.outputs import ChatGenerationChunk
    from langchain_core.tools import tool

    from services.chatbot import graph as agent
    from services.chatbot.tools import TOOLS_BY_NAME

    class AracIsteyenModel(BaseChatModel):
        tur: int = 0

        @property
        def _llm_type(self):
            return "sahte"

        def _generate(self, *a, **k):
            raise NotImplementedError

        async def _astream(self, messages, stop=None, run_manager=None, **kw):
            self.tur += 1
            if self.tur == 1:
                for p in ["Bakı", "yorum"]:
                    yield ChatGenerationChunk(message=AIMessageChunk(content=p))
                yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[{
                    "name": "get_cheapest_foods", "args": '{"k": 1}', "id": "c1", "index": 0}]))
            else:
                # Tool sonrası modelin son turu cevabın kendisidir; kullanıcıya akar.
                for p in ["bir ", "yemek ", "var"]:
                    yield ChatGenerationChunk(message=AIMessageChunk(content=p))

    @tool
    async def get_cheapest_foods(k: int) -> dict:
        """sahte"""
        return {"type": "food_list", "data": [{"food_name": "Adana"}]}

    model = AracIsteyenModel()
    monkeypatch.setattr(agent, "llm_with_tools", lambda *a: model)
    monkeypatch.setattr(agent, "llm", lambda: GenericFakeChatModel(
        messages=iter([AIMessage(content="bir yemek var")])))
    monkeypatch.setattr(agent, "vectorstore", lambda: None)
    monkeypatch.setitem(TOOLS_BY_NAME, "get_cheapest_foods", get_cheapest_foods)

    olaylar = [o async for o in agent.sor_akis("en ucuz")]
    adlar = [o for o, _ in olaylar]

    # İlk olay hemen gelen "düşünüyor" durumu (Chef v2 hız), sonra modelin ilk metni.
    assert olaylar[0] == ("durum", {"asama": "dusunuyor", "tool": None})
    assert adlar[1:3] == ["token", "token"]
    assert "sifirla" in adlar and "durum" in adlar
    sonrasi = olaylar[adlar.index("sifirla") + 1:]
    assert "".join(v["t"] for o, v in sonrasi if o == "token") == "bir yemek var"
    assert ("durum", {"asama": "yaziyor", "tool": None}) in olaylar
    assert olaylar[-1] == ("sonuc", {"type": "food_list", "data": [{"food_name": "Adana"}],
                                     "text": "bir yemek var",
                                     "used_tools": ["get_cheapest_foods"]})


async def test_stream_sessizken_nabiz_yollar(chatbot_client, auth_header, monkeypatch):
    """Tool turunda uzun sessizlik: istemcinin okuma zaman aşımı dolmasın diye SSE yorumu gider."""
    import asyncio

    from services.chatbot import graph as agent
    from services.chatbot.routers import chatbot as uc

    async def yavas(soru, konum=None, gecmis=None):
        await asyncio.sleep(0.2)
        yield "sonuc", {"type": "text", "text": "tamam"}

    monkeypatch.setattr(agent, "sor_akis", yavas)
    monkeypatch.setattr(uc, "NABIZ_S", 0.05)

    resp = await chatbot_client.post(
        "/chatbot/send_prompt/stream", json={"prompt": "x"}, headers=auth_header(SUB)
    )

    assert ": nabiz" in resp.text
    cerceveler = [c for c in resp.text.split("\n\n") if c and not c.startswith(":")]
    govde = "\n\n".join(cerceveler)
    assert [o for o, _ in _sse_ayristir(govde)] == ["sonuc", "bitti"]
