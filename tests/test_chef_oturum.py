"""Chef v2 oturum hafızası (services/chatbot/oturum.py, hafiza/chef-v2.md §15)."""

from uuid import uuid4

import pytest

from services.chatbot import oturum


@pytest.fixture
def sahte_cache(monkeypatch):
    """Redis yerine sözlük: anahtar → değer (TTL de kaydedilir)."""
    depo, sureler = {}, {}

    async def get_json(k):
        return depo.get(k)

    async def set_json(k, v, ttl):
        depo[k] = v
        sureler[k] = ttl

    monkeypatch.setattr(oturum.cache, "get_json", get_json)
    monkeypatch.setattr(oturum.cache, "set_json", set_json)
    return depo, sureler


@pytest.fixture
def sahte_agent(monkeypatch):
    """agent.sor'u yamalar; gelen geçmişi kaydeder (test_chatbot_api.py'deki fikstürün eşi)."""
    from services.chatbot import graph as agent

    kayit = {}

    async def sahte(soru, konum=None, gecmis=None):
        kayit["gecmis"] = gecmis
        return {"type": "food_list", "text": "iki yemek buldum",
                "data": [{"food_name": "Adana Kebap"}], "used_tools": ["get_cheapest_foods"]}

    monkeypatch.setattr(agent, "sor", sahte)
    return kayit


def test_kart_ozeti_ad_ve_isletme():
    veri = [{"business_name": "Kordon Lezzet"}, {"food_name": "Adana", "business_name": "Köşe"}, {"x": 1}]
    assert oturum.kart_ozeti(veri) == "1) Kordon Lezzet, 2) Adana (Köşe)"
    assert oturum.kart_ozeti(None) == ""


def test_sohbet_id_bicimi():
    assert oturum.gecerli_mi(oturum.yeni_sohbet_id())
    assert not oturum.gecerli_mi("../baska-anahtar")
    assert not oturum.gecerli_mi(None)


async def test_kaydet_yukle_ve_mesaj_sirasi(sahte_cache):
    depo, sureler = sahte_cache
    sid = oturum.yeni_sohbet_id()
    await oturum.kaydet("u1", sid, "Ankara'da en iyi yerler?",
                        {"text": "İki yer buldum.", "data": [{"business_name": "A"}, {"business_name": "B"}]})
    kayit = await oturum.yukle("u1", sid)
    m = oturum.mesajlara_cevir(kayit)
    assert [x.type for x in m] == ["human", "ai"]
    assert "1) A, 2) B" in m[1].content          # "ikincisi" sorusu çözülebilsin
    assert set(sureler.values()) == {24 * 3600}


async def test_on_iki_mesaji_asan_kisim_ozete_gider(sahte_cache, monkeypatch):
    giden = []

    async def ozetle(kullanici, sohbet_id, eski, tasan):
        giden.append(len(tasan))

    monkeypatch.setattr(oturum, "_ozetle", ozetle)
    sid = oturum.yeni_sohbet_id()
    for i in range(7):                              # 7 tur = 14 mesaj
        await oturum.kaydet("u1", sid, f"soru {i}", {"text": f"cevap {i}"})
    import asyncio
    await asyncio.sleep(0)
    kayit = await oturum.yukle("u1", sid)
    assert len(kayit["mesajlar"]) == oturum.TUTULAN_MESAJ
    assert kayit["mesajlar"][0]["metin"] == "soru 1"
    assert giden == [2]


async def test_ozet_varsa_basa_sistem_mesaji_olarak_gelir():
    m = oturum.mesajlara_cevir({"ozet": "Acı seviyor, İzmir.", "mesajlar": [{"rol": "kullanici", "metin": "x"}]})
    assert m[0].type == "system" and "Acı seviyor" in m[0].content


# --- uç düzeyi: sohbet_id döner, ikinci soruda geçmiş gelir, başka kullanıcı okuyamaz ---
async def test_uc_sohbet_id_doner_ve_gecmis_tasir(chatbot_client, auth_header, sahte_agent, sahte_cache):
    uid = str(uuid4())
    r1 = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "en ucuz yemek"},
                                   headers=auth_header(uid))
    assert r1.status_code == 200
    sid = r1.json()["sohbet_id"]
    assert oturum.gecerli_mi(sid)
    assert sahte_agent["gecmis"] == []

    r2 = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "ikincisi?", "sohbet_id": sid},
                                   headers=auth_header(uid))
    assert r2.json()["sohbet_id"] == sid
    gecmis = sahte_agent["gecmis"]
    assert [m.type for m in gecmis] == ["human", "ai"]
    assert gecmis[0].content == "en ucuz yemek" and "Adana Kebap" in gecmis[1].content


async def test_baska_kullanici_ayni_sohbet_idyle_gecmisi_goremez(chatbot_client, auth_header, sahte_agent,
                                                                  sahte_cache):
    sahip, yabanci = str(uuid4()), str(uuid4())
    r = await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "gizli soru"}, headers=auth_header(sahip))
    sid = r.json()["sohbet_id"]
    await chatbot_client.post("/chatbot/send_prompt", json={"prompt": "ne konuştuk?", "sohbet_id": sid},
                              headers=auth_header(yabanci))
    assert sahte_agent["gecmis"] == []


def test_isletme_kimlikleri_takip_icin_gecmise_yazilir():
    veri = [{"food_name": "Patates", "business_name": "Kordon Lezzet", "business_id": "b1"},
            {"food_name": "Balık", "business_name": "Kordon Lezzet", "business_id": "b1"},
            {"food_name": "Köfte", "business_name": "Konya Sofrası", "business_id": "b2"}]
    assert oturum.isletme_kimlikleri(veri) == "Kordon Lezzet=b1; Konya Sofrası=b2"
    m = oturum.mesajlara_cevir({"mesajlar": [{"rol": "asistan", "metin": "x", "kartlar": "1) Patates",
                                             "isletmeler": "Kordon Lezzet=b1"}]})
    assert "Kordon Lezzet=b1" in m[0].content and "kullanıcıya gösterme" in m[0].content
