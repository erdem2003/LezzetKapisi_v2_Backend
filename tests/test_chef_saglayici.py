"""Chef sohbet modeli sırası (Gemini → Groq → GPT) ve sağlayıcı sayaçları — services/chatbot/saglayici.py."""
import time
from uuid import uuid4

import pytest

from services.chatbot import saglayici
from services.chatbot.config import settings
from tests.test_odul import cache_acik  # noqa: F401  (fixture)


@pytest.fixture
def uc_anahtar(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "g")
    monkeypatch.setattr(settings, "groq_api_key", "q")
    monkeypatch.setattr(settings, "openai_api_key", "o")
    monkeypatch.setattr(saglayici, "_dolu_bitis", {})
    monkeypatch.setattr(saglayici, "_modeller", {})


def test_sira_anahtari_olanlarla_kurulur(monkeypatch, uc_anahtar):
    assert saglayici.mevcut() == ("gemini", "groq", "gpt")
    monkeypatch.setattr(settings, "groq_api_key", None)
    assert saglayici.mevcut() == ("gemini", "gpt")
    monkeypatch.setattr(settings, "gemini_api_key", None)
    assert saglayici.mevcut() == ("gpt",)      # yalnız OpenAI: eski davranış


def test_kotasi_dolan_siradan_cikar_hepsi_doluysa_yine_denenir(uc_anahtar):
    saglayici._dolu_bitis["gemini"] = time.monotonic() + 60
    assert saglayici.mevcut() == ("groq", "gpt")
    for ad in ("groq", "gpt"):
        saglayici._dolu_bitis[ad] = time.monotonic() + 60
    assert saglayici.mevcut() == ("gemini", "groq", "gpt")


def test_zincir_sirasi_ve_ucretsizde_yeniden_deneme_yok(uc_anahtar):
    z = saglayici.zincir()
    assert type(z.runnable.first).__name__ == "ChatGoogleGenerativeAI"   # imzayı taşıyan Google istemcisi
    assert [f.openai_api_base for f in z.fallbacks] == ["https://api.groq.com/openai/v1", None]
    assert saglayici.model("gemini").max_retries == 0
    assert saglayici.model("gpt").max_retries == 4


async def test_kota_hatasi_saglayiciyi_isaretler_ve_sayar(uc_anahtar, cache_acik):  # noqa: F811
    class Hata429(Exception):
        status_code = 429

    izleyici = saglayici._Izleyici("gemini")
    await izleyici.on_llm_error(Hata429("Quota exceeded for requests per day"))
    assert "gemini" not in saglayici.mevcut()
    assert saglayici._dolu_bitis["gemini"] - time.monotonic() > 30 * 60   # günlük sınır → uzun

    ist = await saglayici.istatistik(1)
    assert ist["toplam"]["gemini"]["hata"] == 1 and ist["toplam"]["gemini"]["kota"] == 1


async def test_gpt_kota_hatasinda_siradan_cikmaz(uc_anahtar, cache_acik):  # noqa: F811
    class Hata429(Exception):
        status_code = 429

    await saglayici._Izleyici("gpt").on_llm_error(Hata429("rate"))
    assert "gpt" in saglayici.mevcut()


async def test_soru_cevabi_veren_saglayiciya_yazilir(uc_anahtar, cache_acik):  # noqa: F811
    saglayici.soru_basladi()
    await saglayici._Izleyici("gemini").on_llm_end(None)     # araç çağrısı turu
    await saglayici._Izleyici("groq").on_llm_end(None)       # son cevabı Groq verdi
    await saglayici.soru_bitti()
    ist = await saglayici.istatistik(7)
    assert ist["toplam"]["groq"]["soru"] == 1 and ist["toplam"]["gemini"]["soru"] == 0
    assert ist["toplam"]["gemini"]["cagri"] == 1 and ist["toplam"]["groq"]["cagri"] == 1
    assert len(ist["gunluk"]) == 7 and ist["gunluk"][-1]["saglayicilar"]["groq"]["soru"] == 1


async def test_admin_ucu_yalniz_admin(chatbot_client, auth_header, cache_acik):  # noqa: F811
    r = await chatbot_client.get("/chatbot/admin/llm-istatistik", headers=auth_header(str(uuid4())))
    assert r.status_code == 403
    r = await chatbot_client.get("/chatbot/admin/llm-istatistik?gun=3", headers=auth_header(str(uuid4()), "admin"))
    assert r.status_code == 200
    veri = r.json()
    assert veri["sira"] == ["gemini", "groq", "gpt"] and len(veri["gunluk"]) == 3


def test_parca_listesi_duz_metne_cevrilir():
    from langchain_core.messages import AIMessage
    parcalar = [{"type": "thinking", "thinking": "gizli"}, {"type": "text", "text": "Merhaba "}, {"type": "text", "text": "dünya"}]
    assert saglayici.metin(parcalar) == "Merhaba dünya"
    assert saglayici.metin("düz") == "düz" and saglayici.metin(None) == ""
    m = saglayici._duz_metin(AIMessage(content=parcalar, additional_kwargs={"imza": "x"}))
    assert m.content == "Merhaba dünya" and m.additional_kwargs == {"imza": "x"}
