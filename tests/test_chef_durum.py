"""
Chef v2 durum ekranları ve sesli okuma (hafiza/chef-v2.md §19) — OpenAI'ye ÇIKILMAZ.

Sınanan sözleşme (hepsi isteğe bağlı alan; eski istemci yok sayar):
  * kota: her yanıtta {limit, kalan, yenilenme_s}; dolunca 429 + X-Hata-Kodu: kota_doldu +
    pencerenin GERÇEK kalan süresi (Retry-After)
  * durum: "kapsam_disi" (model işareti, istemciye hiç sızmaz — akışta da) · "bos"
  * hata kodu: OpenAI yoğun/erişilemez → servis_yogun (503 + Retry-After / SSE kod+tekrar_s)
  * /speak: ses parça parça akar, `hiz` OpenAI'ye geçer, aralık dışı 422
"""

from uuid import uuid4

import httpx
import pytest

from services.chatbot import graph as agent


def _sse(metin: str) -> list[tuple[str, dict]]:
    import json
    olaylar = []
    for blok in metin.strip().split("\n\n"):
        satirlar = dict(s.split(": ", 1) for s in blok.splitlines() if not s.startswith(":"))
        if "event" in satirlar:
            olaylar.append((satirlar["event"], json.loads(satirlar["data"])))
    return olaylar


@pytest.fixture
def cevap_ver(monkeypatch):
    def kur(cevap: dict):
        async def sahte(soru, konum=None, gecmis=None):
            return dict(cevap)
        monkeypatch.setattr(agent, "sor", sahte)
    return kur


# --------------------------------------------------------------------------- kota
@pytest.fixture
async def cache_acik():
    """Kota sayacı Cache Redis'te; testte lifespan çalışmadığı için elle açılır (test_odul deseni)."""
    from shared import cache

    client = await cache.init_cache("redis://localhost:6379/1")
    try:
        await client.ping()
    except Exception:
        await cache.close_cache()
        pytest.skip("Cache Redis erişilemiyor; kota sınanamıyor.")
    yield client
    await cache.close_cache()


async def test_yanit_kota_bilgisi_tasir(chatbot_client, auth_header, cevap_ver, cache_acik):
    cevap_ver({"type": "text", "text": "Merhaba!"})
    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "selam"},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 200, r.text
    kota = r.json()["kota"]
    assert kota["limit"] == 4 and kota["kalan"] == 3   # 2026-12-05: saatte 4 soru
    assert 0 < kota["yenilenme_s"] <= 3600
    assert kota["bonus"] == 0 and kota["toplam"] == 3


async def test_kota_ucu_bonusu_toplama_katar(chatbot_client, auth_header, cache_acik):
    """Kasa / reklam bonusu Chef başlığındaki sayıya eklenir (2026-12-07 tutarsızlık düzeltmesi)."""
    from uuid import uuid4
    from shared import odul
    sub = uuid4()
    await cache_acik.set(odul.bonus_key("chatbot", str(sub)), 5)
    r = await chatbot_client.get("/chatbot/kota", headers=auth_header(sub))
    assert r.status_code == 200
    k = r.json()
    assert k["limit"] == 4 and k["kalan"] == 4 and k["bonus"] == 5 and k["toplam"] == 9


async def test_kota_dolunca_429_kod_ve_gercek_bekleme(chatbot_client, auth_header, cevap_ver, cache_acik):
    """Retry-After önceden hep 3600 yazıyordu; kota ekranı "yenilenmesine X dk" diyebilsin
    diye pencerenin gerçek kalan süresi dönmeli."""
    cevap_ver({"type": "text", "text": "x"})
    sub = str(uuid4())
    await cache_acik.set(f"rl:chatbot:{sub}", 10, ex=120)

    resp = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "x"},
                                     headers=auth_header(sub))
    assert resp.status_code == 429
    assert resp.headers["x-hata-kodu"] == "kota_doldu"
    assert 0 < int(resp.headers["retry-after"]) <= 120


# --------------------------------------------------------------------------- durum
def test_kapsam_isareti_ayiklanir_ve_durum_konur():
    c = agent._son_cevap({"final_response": {"type": "text", "text": "[KAPSAM_DISI] Ben yemek asistanıyım."}})
    assert c["text"] == "Ben yemek asistanıyım." and c["durum"] == "kapsam_disi"

    normal = agent._son_cevap({"final_response": {"type": "text", "text": "[1] numara güzel."}})
    assert normal["text"] == "[1] numara güzel." and "durum" not in normal


def test_arac_bos_liste_dondururse_durum_bos():
    c = agent._son_cevap({"final_response": {"type": "food_list", "data": [], "text": "Yok."},
                          "used_tools": ["get_foods_by_price_range"]})
    assert c["durum"] == "bos"
    dolu = agent._son_cevap({"final_response": {"type": "food_list", "data": [{"a": 1}], "text": "Var."},
                             "used_tools": ["get_cheapest_foods"]})
    assert "durum" not in dolu


async def test_akista_kapsam_isareti_istemciye_sizmaz(monkeypatch):
    """İşaret parçalara bölünmüş gelse de token olaylarında görünmemeli."""
    from langchain_core.language_models import BaseChatModel
    from langchain_core.messages import AIMessageChunk
    from langchain_core.outputs import ChatGenerationChunk

    class Model(BaseChatModel):
        @property
        def _llm_type(self):
            return "sahte"

        def _generate(self, *a, **k):
            raise NotImplementedError

        async def _astream(self, messages, stop=None, run_manager=None, **kw):
            for p in ["[KAP", "SAM_DI", "SI] ", "Ben yemek ", "asistanıyım."]:
                yield ChatGenerationChunk(message=AIMessageChunk(content=p))

    monkeypatch.setattr(agent, "llm_with_tools", lambda *a: Model())
    monkeypatch.setattr(agent, "vectorstore", lambda: None)

    olaylar = [o async for o in agent.sor_akis("hava nasıl")]
    akan = "".join(v["t"] for o, v in olaylar if o == "token")
    assert akan == "Ben yemek asistanıyım."
    sonuc = dict(olaylar)["sonuc"]
    assert sonuc["durum"] == "kapsam_disi" and sonuc["text"] == "Ben yemek asistanıyım."


async def test_durum_yanitta_doner(chatbot_client, auth_header, cevap_ver):
    cevap_ver({"type": "text", "text": "Ben yemek asistanıyım.", "durum": "kapsam_disi"})
    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "hava"},
                                  headers=auth_header(str(uuid4())))
    assert r.json()["durum"] == "kapsam_disi"


# --------------------------------------------------------------------------- hata kodları
def _zaman_asimi():
    import openai
    return openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.com/v1/x"))


async def test_openai_yogunsa_503_servis_yogun(chatbot_client, auth_header, monkeypatch):
    async def patla(soru, konum=None, gecmis=None):
        raise _zaman_asimi()
    monkeypatch.setattr(agent, "sor", patla)

    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "x"},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 503
    assert r.headers["x-hata-kodu"] == "servis_yogun"
    assert int(r.headers["retry-after"]) > 0


async def test_akista_openai_yogunsa_hata_kodu(chatbot_client, auth_header, monkeypatch):
    async def patla(soru, konum=None, gecmis=None):
        yield "durum", {"asama": "dusunuyor", "tool": None}
        raise _zaman_asimi()
    monkeypatch.setattr(agent, "sor_akis", patla)

    r = await chatbot_client.post("/chatbot/send_prompt/stream", json={"prompt": "x"},
                                  headers=auth_header(str(uuid4())))
    hata = dict(_sse(r.text))["hata"]
    assert hata["kod"] == "servis_yogun" and hata["tekrar_s"] > 0


async def test_bilinmeyen_hata_genel_kod_eski_mesaj(chatbot_client, auth_header, monkeypatch):
    async def patla(soru, konum=None, gecmis=None):
        raise ValueError("ic ayrinti")
    monkeypatch.setattr(agent, "sor", patla)

    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "x"},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 502 and r.headers["x-hata-kodu"] == "genel"
    assert r.json()["detail"] == "Asistan yanıt üretemedi."


# --------------------------------------------------------------------------- sesli okuma
@pytest.fixture
def sahte_tts(monkeypatch):
    import openai

    kayit = {}

    class Yanit:
        async def iter_bytes(self, boy):
            for p in (b"ID3", b"ses1", b"ses2"):
                yield p

    class Baglam:
        async def __aenter__(self):
            return Yanit()

        async def __aexit__(self, *a):
            kayit["kapandi"] = True

    class Istemci:
        def __init__(self, **kw):
            speech = type("S", (), {})()
            speech.with_streaming_response = type("W", (), {})()

            def create(**kw):
                kayit.update(kw)
                return Baglam()
            speech.with_streaming_response.create = create
            self.audio = type("A", (), {"speech": speech})()

    monkeypatch.setattr(openai, "AsyncOpenAI", Istemci)
    return kayit


async def test_speak_parca_parca_akar_ve_hiz_gecer(chatbot_client, auth_header, sahte_tts):
    r = await chatbot_client.post("/chatbot/speak", json={"text": "Merhaba.", "hiz": 1.25},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/mpeg"
    assert r.content == b"ID3ses1ses2"
    assert sahte_tts["speed"] == 1.25 and sahte_tts["kapandi"]


async def test_speak_varsayilan_hiz_ve_aralik_disi_422(chatbot_client, auth_header, sahte_tts):
    r = await chatbot_client.post("/chatbot/speak", json={"text": "Merhaba."},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 200 and sahte_tts["speed"] == 1.0
    r = await chatbot_client.post("/chatbot/speak", json={"text": "x", "hiz": 3},
                                  headers=auth_header(str(uuid4())))
    assert r.status_code == 422
