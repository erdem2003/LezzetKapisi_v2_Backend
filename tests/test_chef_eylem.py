"""
Chef v2 eylemleri (#88 · hafiza/chef-v2.md §22) — taslak/özet kartları, yazma YOK.

Sınanan sözleşme:
  * propose_reservation uygunluğu kontrol eder; uygunsa taslak, değilse en yakın 3 boş saat
  * rezervasyon almayan işletme / kimliksiz istek / anlaşılmayan tarih → açıklayıcı boş sonuç
  * eylem kartları önbelleğe GİRMEZ (az önce dolan saat bayat gösterilmesin)
  * business iç uçları internal token ister
  * yönlendirici eylem niyetlerini tanır; araçlar kayıt defterinde
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from services.chatbot import kimlik
from services.chatbot.tools import TOOLS_BY_NAME
from services.chatbot.tools import eylem_tools as e

IST = timezone(timedelta(hours=3))
BID = uuid4()


def _slot(saat: int, dakika: int = 0, uygun: bool = True) -> dict:
    b = datetime.now(IST).replace(hour=saat, minute=dakika, second=0, microsecond=0) + timedelta(days=1)
    return {"baslangic": b.isoformat(), "bitis": (b + timedelta(hours=2)).isoformat(),
            "uygun": uygun, "masa_sayisi": 1 if uygun else 0, "oneri": None}


@pytest.fixture
def sahte_isletme(monkeypatch):
    durum = {"uygun": {"aktif": True, "otomatik_onay": False, "iptal_son_dk": 120, "slotlar": [], "en_yakin": None}}

    async def idler(ids, names):
        return [BID]

    async def by_ids(client, ids):
        return [{"business_id": str(BID), "business_name": "Kordon Lezzet", "profile_photo": None}]

    async def uygun(client, bid, tarih, kisi):
        return durum["uygun"]

    monkeypatch.setattr(e, "isletme_idleri", idler)
    monkeypatch.setattr(e.business_repo, "by_ids", by_ids)
    monkeypatch.setattr(e.business_repo, "rezervasyon_uygun", uygun)
    kimlik.ayarla(str(uuid4()))
    yield durum
    kimlik.ayarla(None)


async def test_uygun_saatte_taslak_doner(sahte_isletme):
    sahte_isletme["uygun"]["slotlar"] = [_slot(19), _slot(20), _slot(21)]
    r = await e.propose_reservation.ainvoke({"tarih": "yarın", "saat": "20:00", "kisi": 4,
                                             "business_names": ["Kordon Lezzet"]})
    kart = r["data"][0]
    assert r["type"] == "rezervasyon_taslak"
    assert kart["uygun"] and kart["alternatifler"] == []
    assert kart["kisi"] == 4 and kart["onay_gerekir"] is True
    assert datetime.fromisoformat(kart["baslangic"]).hour == 20


async def test_dolu_saatte_en_yakin_uc_alternatif(sahte_isletme):
    """Figma 31 "saat az önce doldu": istenen dolu → en yakın boş saatler, uzaklık sırasıyla."""
    sahte_isletme["uygun"]["slotlar"] = [_slot(17), _slot(19, 30), _slot(20, uygun=False), _slot(21), _slot(23)]
    r = await e.propose_reservation.ainvoke({"tarih": "yarın", "saat": "20:00", "business_names": ["Kordon"]})
    kart = r["data"][0]
    assert kart["uygun"] is False
    saatler = [datetime.fromisoformat(a).strftime("%H:%M") for a in kart["alternatifler"]]
    assert saatler == ["19:30", "21:00", "17:00"]


async def test_rezervasyon_almayan_isletme(sahte_isletme):
    sahte_isletme["uygun"]["aktif"] = False
    r = await e.propose_reservation.ainvoke({"tarih": "yarın", "saat": "20:00", "business_names": ["Kordon"]})
    assert r["count"] == 0 and "rezervasyon almıyor" in r["note"]


async def test_anlasilmayan_tarih_ve_kimliksiz(sahte_isletme):
    r = await e.propose_reservation.ainvoke({"tarih": "geçen salı", "saat": "20:00", "business_names": ["K"]})
    assert r["count"] == 0 and "Tarih" in r["note"]
    kimlik.ayarla(None)
    r = await e.propose_reservation.ainvoke({"tarih": "yarın", "saat": "20:00", "business_names": ["K"]})
    assert r["count"] == 0 and "giriş" in r["note"]


def test_tarih_ve_saat_cozumleme():
    bugun = datetime.now(IST).date()
    assert e._tarih("bu akşam") == bugun
    assert e._tarih("yarın") == bugun + timedelta(days=1)
    assert e._tarih("2026-12-31").isoformat() == "2026-12-31"
    assert e._saat("20.30").strftime("%H:%M") == "20:30" and e._saat("akşam") is None


def test_eylem_kartlari_onbellege_girmez():
    from services.chatbot.repository import onbellek

    assert any(p in "/business-api/businesses/x/rezervasyon/uygun" for p in onbellek._TAZE)
    assert any(p in "/business-api/internal/users/u/cekilis-ozeti" for p in onbellek._TAZE)
    assert any(p in "/business-api/internal/firsatlar/yakinimda" for p in onbellek._TAZE)


def test_yonlendirici_ve_kayit_defteri():
    from services.chatbot.yonlendirici import arac_kumesi

    for ad in ("propose_reservation", "get_my_reservations", "get_my_raffles", "get_deals_nearby"):
        assert ad in TOOLS_BY_NAME, f"{ad} kayıt defterinde yok — model görmez"
    kume = arac_kumesi("Kordon'da yarın 20:00 için masa ayırt", set(TOOLS_BY_NAME))
    assert "propose_reservation" in kume
    assert "get_my_raffles" in arac_kumesi("çekiliş sonucu ne oldu", set(TOOLS_BY_NAME))


async def test_ic_uclar_token_ister_ve_bos_kullanicida_bos_doner(business_client, internal_headers):
    uid = uuid4()
    for yol in (f"/business-api/internal/users/{uid}/rezervasyonlar",
                f"/business-api/internal/users/{uid}/cekilis-ozeti",
                "/business-api/internal/firsatlar/yakinimda?lat=38.42&lng=27.14"):
        assert (await business_client.get(yol)).status_code in (401, 403)
        r = await business_client.get(yol, headers=internal_headers)
        assert r.status_code == 200, r.text
    assert (await business_client.get(f"/business-api/internal/users/{uid}/rezervasyonlar",
                                      headers=internal_headers)).json() == []
    ozet = (await business_client.get(f"/business-api/internal/users/{uid}/cekilis-ozeti",
                                      headers=internal_headers)).json()
    assert ozet == {"katildiklari": [], "kuponlar": []}


async def test_grup_oylama_taslagi(monkeypatch):
    b1, b2 = uuid4(), uuid4()

    async def idler(ids, names):
        return [b1, b2]

    async def by_ids(client, ids):
        return [{"business_id": str(b), "business_name": f"Yer {i}"} for i, b in enumerate(ids)]

    monkeypatch.setattr(e, "isletme_idleri", idler)
    monkeypatch.setattr(e.business_repo, "by_ids", by_ids)
    kimlik.ayarla(str(uuid4()))
    try:
        r = await e.propose_group_decision.ainvoke({"business_names": ["A", "B"], "baslik": "Cuma akşamı"})
        assert r["type"] == "karar_taslak"
        assert r["data"][0]["baslik"] == "Cuma akşamı" and len(r["data"][0]["adaylar"]) == 2

        async def tek(ids, names):
            return [b1]
        monkeypatch.setattr(e, "isletme_idleri", tek)
        r = await e.propose_group_decision.ainvoke({"business_names": ["A"]})
        assert r["count"] == 0 and "en az 2" in r["note"]
    finally:
        kimlik.ayarla(None)
