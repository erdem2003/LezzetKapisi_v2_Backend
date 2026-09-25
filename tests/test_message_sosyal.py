"""
Sosyal keşif — "arkadaşlarının puanı" ve arkadaş aktivitesi (Faz 8 / #65).

Mimari kural burada sınanıyor: arkadaşlık message_db'de, yıldız business_db'de ve
aralarında JOIN YOK. Business servisi message'dan id LİSTESİ alır, kendi tablosunu
sorgular. Testte message servisi ayakta değil — istemci monkeypatch'lenir, çünkü
sınanan şey HTTP değil, sınırın doğru çizilip çizilmediği:

  • arkadaş olmayanın puanı sızmamalı,
  • message erişilemezse uç 200 dönüp rozet çizmemeli (fail-soft),
  • akış iki tablodan (yıldız + yorum) tek sıralı liste üretmeli.
"""

from uuid import uuid4

import pytest_asyncio

LAT, LNG = 39.9208, 32.8541

ELIF = str(uuid4())
MERT = str(uuid4())
YABANCI = str(uuid4())


@pytest_asyncio.fixture
def arkadaslar(monkeypatch):
    """message servisinin cevabını sahteler: ELIF'in tek arkadaşı MERT."""
    from services.business import message_client
    from uuid import UUID

    async def sahte(user_id):
        return [UUID(MERT)] if str(user_id) == ELIF else []

    monkeypatch.setattr(message_client, "arkadas_idleri", sahte)
    return sahte


async def _isletme_ac(client, auth_header, bid):
    resp = await client.post(
        "/business-api/businesses",
        json={"business_name": "Sosyal Test Ocakbaşı", "city": "06",
              "latitude": LAT, "longitude": LNG,
              "profile_photo": "https://ornek/foto.jpg"},
        headers=auth_header(bid, "business"),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["business_id"]


async def _yildiz_ver(client, auth_header, bid, kim, deger):
    resp = await client.post(
        f"/business-api/businesses/{bid}/star",
        json={"star_value": deger},
        headers=auth_header(kim, role="user"),
    )
    assert resp.status_code in (200, 201), resp.text


async def test_arkadas_puani_yalniz_arkadaslari_sayar(business_client, auth_header, arkadaslar):
    """Yabancının oyu ortalamaya KARIŞMAZ — 'arkadaşlarının puanı' iddiası budur."""
    bid = await _isletme_ac(business_client, auth_header, str(uuid4()))
    await _yildiz_ver(business_client, auth_header, bid, MERT, 5.0)
    await _yildiz_ver(business_client, auth_header, bid, YABANCI, 1.0)

    resp = await business_client.get(
        f"/business-api/businesses/{bid}/friend-stars", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 200
    veri = resp.json()
    assert veri["adet"] == 1
    assert veri["ortalama"] == 5.0
    assert [o["user_id"] for o in veri["oylar"]] == [MERT]


async def test_arkadasi_olmayan_icin_rozet_yok(business_client, auth_header, arkadaslar):
    """Arkadaşı olmayan kullanıcı: ortalama None, adet 0 — uydurma sayı yok."""
    bid = await _isletme_ac(business_client, auth_header, str(uuid4()))
    await _yildiz_ver(business_client, auth_header, bid, MERT, 4.0)

    resp = await business_client.get(
        f"/business-api/businesses/{bid}/friend-stars", headers=auth_header(YABANCI, role="user")
    )
    assert resp.json()["ortalama"] is None
    assert resp.json()["adet"] == 0


async def test_message_servisi_dusukse_uc_ayakta_kalir(business_client, auth_header, monkeypatch):
    """FAIL-SOFT: sosyal katman bir süstür, ana ekranı düşürmez."""
    from services.business import message_client

    async def patla(user_id):
        raise RuntimeError("message servisi yok")

    # Gerçek istemci hatayı kendi içinde yutup boş liste döndürmeli.
    monkeypatch.setattr(message_client.httpx, "AsyncClient", _PatlayanIstemci)

    bid = await _isletme_ac(business_client, auth_header, str(uuid4()))
    resp = await business_client.get(
        f"/business-api/businesses/{bid}/friend-stars", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 200
    assert resp.json()["adet"] == 0


class _PatlayanIstemci:
    """message servisine gidilemiyormuş gibi davranan httpx.AsyncClient taklidi."""

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **kw):
        raise ConnectionError("baglanti yok")


async def test_arkadas_aktivitesi_yildiz_ve_yorumu_birlestirir(
    business_client, auth_header, arkadaslar
):
    """Akış tek sıralı liste: yıldız ve yorum aynı zaman çizgisinde."""
    bid = await _isletme_ac(business_client, auth_header, str(uuid4()))
    await _yildiz_ver(business_client, auth_header, bid, MERT, 4.5)
    yorum = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Ocakbaşı ateşi doğru, et taze."},
        headers=auth_header(MERT, role="user"),
    )
    assert yorum.status_code == 201, yorum.text

    resp = await business_client.get(
        "/business-api/social/friend-activity", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 200
    turler = [o["tur"] for o in resp.json()]
    assert set(turler) == {"star", "comment"}
    assert all(o["user_id"] == MERT for o in resp.json())
    # İşletme adı akışta hazır geliyor (mobil ikinci istek atmasın).
    assert resp.json()[0]["business_name"] == "Sosyal Test Ocakbaşı"


async def test_isletme_hesabi_sosyal_ucu_cagiramaz(business_client, auth_header, arkadaslar):
    """Sosyal katman kullanıcıya ait: işletme hesabı için anlamı yok (403)."""
    bid = await _isletme_ac(business_client, auth_header, str(uuid4()))
    resp = await business_client.get(
        f"/business-api/businesses/{bid}/friend-stars",
        headers=auth_header(str(uuid4()), role="business"),
    )
    assert resp.status_code == 403


async def test_isletme_mesajlasmayi_kapatip_acabilir(business_client, auth_header):
    """#64 — PATCH messaging_enabled. Mobil anahtar bu ucu çağırır; alan repository'ye
    iletilmediğinde uç 500 dönüyordu (canlı uçtan uca denemede yakalandı)."""
    bid = uuid4()
    await _isletme_ac(business_client, auth_header, bid)
    sahip = auth_header(bid, role="business")

    r = await business_client.patch(
        f"/business-api/businesses/{bid}", json={"messaging_enabled": False}, headers=sahip
    )
    assert r.status_code == 200, r.text
    assert r.json()["messaging_enabled"] is False

    # Başka alanı değiştiren PATCH anahtarı geri AÇMAMALI (kısmi güncelleme).
    r = await business_client.patch(
        f"/business-api/businesses/{bid}", json={"description": "yeni"}, headers=sahip
    )
    assert r.json()["messaging_enabled"] is False

    r = await business_client.patch(
        f"/business-api/businesses/{bid}", json={"messaging_enabled": True}, headers=sahip
    )
    assert r.json()["messaging_enabled"] is True
