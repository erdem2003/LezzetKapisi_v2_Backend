"""
İşletme Chef'i (Faz 13.6 · hafiza/chef-v2.md §25) + #28 haftalık aksiyon kartı.

Sınanan sözleşme:
  * işletme araçları yalnız business rolünde bağlanır ve çalışır (iki katman)
  * #28 aksiyonları KURAL tabanlı; her biri sayıyla gerekçeli, en fazla 3, önem sırasıyla
  * chef-ozet iç ucu token ister; olmayan işletmede `bulunamadi`
  * kampanya TASLAK döner (yayınlamaz), süre 1–30 gün aralığına kırpılır
"""

from datetime import datetime
from uuid import uuid4

import pytest

from services.business.routers.chef_ic import aksiyonlar
from services.chatbot import kimlik
from services.chatbot.tools import isletme_tools as it


def _ozet(**ek) -> dict:
    o = {"cevapsiz_yorum": 0, "artan_sikayet": None, "average_star": 4.0, "rakipler": [],
         "hafta": {"bu_ort": 4.0, "gecen_ort": 4.0, "bu_oy": 5, "bu_yorum": 2, "gecen_yorum": 3}}
    o.update(ek)
    return o


def test_aksiyon_yoksa_bos():
    assert aksiyonlar(_ozet()) == []


def test_aksiyonlar_onem_sirasi_ve_en_fazla_uc():
    o = _ozet(cevapsiz_yorum=5,
              artan_sikayet={"etiket": "porsiyon", "bu": 6, "onceki": 1.0, "ornek": "çok az"},
              hafta={"bu_ort": 3.2, "gecen_ort": 4.1, "bu_oy": 9, "bu_yorum": 4, "gecen_yorum": 2},
              rakipler=[{"business_name": "Rakip", "average_star": 4.7}])
    a = aksiyonlar(o)
    assert len(a) == 3
    assert [x["oncelik"] for x in a] == [1, 1, 2]
    assert "5 yoruma" in a[0]["baslik"] and "porsiyon" in a[1]["baslik"]
    assert "4.1 → 3.2" in a[2]["gerekce"]


def test_iki_haftadir_yorum_yoksa_kampanya_onerisi():
    a = aksiyonlar(_ozet(hafta={"bu_ort": None, "gecen_ort": None, "bu_oy": 0, "bu_yorum": 0, "gecen_yorum": 0}))
    assert a and "kampanya" in a[0]["baslik"]


@pytest.fixture
def rol():
    def kur(r):
        kimlik.ayarla(str(uuid4())); kimlik.rol_ayarla(r)
    yield kur
    kimlik.ayarla(None); kimlik.rol_ayarla(None)


async def test_kullanici_isletme_aracini_calistiramaz(rol):
    rol("user")
    for arac, girdi in ((it.get_my_business_summary, {}), (it.get_my_menu_performance, {}),
                        (it.draft_campaign, {"baslik": "Çaya tatlı bizden"})):
        r = await arac.ainvoke(girdi)
        assert r["count"] == 0 and "işletme hesabı" in r["note"]


async def test_kampanya_taslagi_yayinlamaz_ve_sureyi_kirpar(rol):
    rol("business")
    r = await it.draft_campaign.ainvoke({"baslik": "  Hafta içi 15-17 çaya tatlı  ", "gun": 90})
    kart = r["data"][0]
    assert r["type"] == "kampanya_taslak" and kart["title"] == "Hafta içi 15-17 çaya tatlı"
    gun = (datetime.fromisoformat(kart["expires_at"]).date() - datetime.now().date()).days
    assert 29 <= gun <= 31
    assert (await it.draft_campaign.ainvoke({"baslik": "a"}))["count"] == 0


async def test_menu_performansi_iyi_ve_zayif(rol, monkeypatch):
    rol("business")
    menu = [{"menu_id": str(i), "food_name": f"Y{i}", "average_star": s, "count_star": c}
            for i, (s, c) in enumerate([(4.8, 10), (4.5, 5), (4.2, 3), (3.9, 4), (2.5, 6), (2.0, 2), (5.0, 1)])]

    async def list_foods(client, **kw):
        return menu
    monkeypatch.setattr(it.menu_repo, "list_foods", list_foods)
    r = await it.get_my_menu_performance.ainvoke({})
    gruplar = [(y["grup"], y["food_name"]) for y in r["data"]]
    assert gruplar[:3] == [("yildiz", "Y0"), ("yildiz", "Y1"), ("yildiz", "Y2")]
    assert ("zayif", "Y5") in gruplar and all(n != "Y6" for _, n in gruplar)   # 1 oylu yemek sayılmaz


async def test_chef_ozet_ic_ucu(business_client, internal_headers):
    yol = f"/business-api/internal/businesses/{uuid4()}/chef-ozet"
    assert (await business_client.get(yol)).status_code in (401, 403)
    assert (await business_client.get(yol, headers=internal_headers)).json() == {"bulunamadi": True}


async def test_chef_ozet_gercek_isletme(business_client, auth_header, internal_headers):
    bid = uuid4()
    await business_client.post("/business-api/businesses", headers=auth_header(bid, "business"),
                               json={"business_name": "Chef Test", "city": "35", "latitude": 38.42,
                                     "longitude": 27.14, "profile_photo": "https://o/f.jpg"})
    j = (await business_client.get(f"/business-api/internal/businesses/{bid}/chef-ozet",
                                   headers=internal_headers)).json()
    assert j["business_name"] == "Chef Test" and j["cevapsiz_yorum"] == 0
    assert set(j["hafta"]) >= {"bu_ort", "gecen_ort", "bu_oy", "bu_yorum", "gecen_yorum"}
    assert isinstance(j["aksiyonlar"], list) and isinstance(j["rakipler"], list)
