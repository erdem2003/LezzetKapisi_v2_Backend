"""
Message servisi — gerçek zamanlı katman (F4).

Burada sınanan şey WebSocket'in kendisi değil, **sözleşmesi**:
  • Token'sız bağlantı kabul edilmez.
  • Mesaj gönderilince alıcının soketine `message.new` düşer.
  • Alıcı bağlı olsa da push ÜRETİLİR (bağlı ≠ o sohbeti görüyor; bastırma mobilde).
  • Bağlantı koptuğunda hiçbir şey kaybolmaz: `?after=` ile fark kayıpsız gelir.
  • Pub/Sub'dan geri gelen KENDİ duyurumuz ikinci kez teslim edilmez.

Çok replica'lı teslim (iki sürecin Redis üzerinden haberleşmesi) burada değil,
compose'ta `--scale message=2` ile ölçülür (F9 doğrulama adımı).
"""

from uuid import uuid4

import pytest_asyncio

ELIF = str(uuid4())
MERT = str(uuid4())


@pytest_asyncio.fixture
async def sahte_soket():
    """ConnectionManager'a takılan minimal soket: gönderilenleri toplar."""

    class SahteWS:
        def __init__(self):
            self.gelen = []

        async def send_json(self, veri):
            self.gelen.append(veri)

    return SahteWS()


async def _arkadas_ve_sohbet(client, auth_header, a, b):
    istek = await client.post(
        "/message-api/friends/requests", json={"to_user": b}, headers=auth_header(a, role="user")
    )
    rid = istek.json()["request_id"]
    await client.post(f"/message-api/friends/requests/{rid}/accept", headers=auth_header(b, role="user"))
    conv = await client.post(
        "/message-api/conversations", json={"other_user_id": b}, headers=auth_header(a, role="user")
    )
    return conv.json()["conversation_id"]


async def test_mesaj_bagli_alicinin_soketine_dusum(message_client, auth_header, sahte_soket):
    """Mesaj gönderilince alıcının açık soketine `message.new` yazılır."""
    from services.message.realtime.manager import manager

    cid = await _arkadas_ve_sohbet(message_client, auth_header, ELIF, MERT)
    await manager.ekle(MERT, sahte_soket)
    try:
        await message_client.post(
            f"/message-api/conversations/{cid}/messages",
            json={"body": "geldim"},
            headers=auth_header(ELIF, role="user"),
        )
    finally:
        await manager.cikar(MERT, sahte_soket)

    assert len(sahte_soket.gelen) == 1
    olay = sahte_soket.gelen[0]
    assert olay["type"] == "message.new"
    assert olay["message"]["body"] == "geldim"
    assert olay["message"]["sender_id"] == ELIF


async def test_okundu_karsi_tarafa_duyurulur(message_client, auth_header, sahte_soket):
    """Çift tik: alıcı okuyunca GÖNDERENİN soketine `message.read` düşer."""
    from services.message.realtime.manager import manager

    cid = await _arkadas_ve_sohbet(message_client, auth_header, ELIF, MERT)
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "okudun mu?"},
        headers=auth_header(ELIF, role="user"),
    )

    await manager.ekle(ELIF, sahte_soket)
    try:
        await message_client.post(
            f"/message-api/conversations/{cid}/read", headers=auth_header(MERT, role="user")
        )
    finally:
        await manager.cikar(ELIF, sahte_soket)

    assert sahte_soket.gelen[-1]["type"] == "message.read"
    assert sahte_soket.gelen[-1]["reader_id"] == MERT


async def test_bagli_aliciya_da_push_gider(message_client, auth_header, sahte_soket, monkeypatch):
    """2026-09-25 kararı: WebSocket'le bağlı olmak o sohbeti görmek demek değil
    (uygulama açık, kullanıcı başka ekranda). Push her durumda üretilir; aynı sohbet
    açıksa mobil bastırır. Önceki sürüm burada `yayinlar == []` bekliyordu."""
    from shared import event_bus
    from services.message.realtime.manager import manager

    yayinlar = []

    async def sahte_publish(stream, fields, **kw):
        yayinlar.append((stream, fields))
        return "0-0"

    monkeypatch.setattr(event_bus, "publish", sahte_publish)

    cid = await _arkadas_ve_sohbet(message_client, auth_header, ELIF, MERT)
    yayinlar.clear()   # arkadaşlık olaylarının bildirimlerini sayma

    # 1) Alıcı bağlıyken
    await manager.ekle(MERT, sahte_soket)
    try:
        await message_client.post(
            f"/message-api/conversations/{cid}/messages",
            json={"body": "ekrandasin"},
            headers=auth_header(ELIF, role="user"),
        )
    finally:
        await manager.cikar(MERT, sahte_soket)
    assert len(yayinlar) == 1, "bagli aliciya da push gitmeli"
    yayinlar.clear()

    # 2) Alıcı bağlı DEĞİLKEN
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "cevrimdisisin"},
        headers=auth_header(ELIF, role="user"),
    )
    assert len(yayinlar) == 1
    assert yayinlar[0][1]["type"] == event_bus.EVENT_PUSH_NEW_MESSAGE
    assert yayinlar[0][1]["recipient_id"] == MERT


async def test_cevrimdisi_mesajlar_after_ile_kayipsiz_gelir(message_client, auth_header):
    """Bağlantı koptuğunda birikmez, KAYBOLMAZ: fark `?after=` ile çekilir.

    WebSocket'in düşmesi veri kaybı değil, yalnızca gecikmedir — F4 sözleşmesinin
    en önemli maddesi budur."""
    cid = await _arkadas_ve_sohbet(message_client, auth_header, ELIF, MERT)

    ilk = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "ilk"},
        headers=auth_header(ELIF, role="user"),
    )
    imlec = ilk.json()["created_at"]

    # Mert çevrimdışıyken 20 mesaj
    for i in range(20):
        await message_client.post(
            f"/message-api/conversations/{cid}/messages",
            json={"body": f"mesaj {i}"},
            headers=auth_header(ELIF, role="user"),
        )

    fark = await message_client.get(
        f"/message-api/conversations/{cid}/messages?after={imlec}&limit=100",
        headers=auth_header(MERT, role="user"),
    )
    govde = [m["body"] for m in fark.json()]
    assert govde == [f"mesaj {i}" for i in range(20)], "eksik ya da cift mesaj var"


async def test_kendi_yayinimiz_ikinci_kez_teslim_edilmez(sahte_soket):
    """Pub/Sub'a bıraktığımız duyuru bize geri gelir; `_kaynak` damgası onu eler.

    Bu olmasaydı gönderenin süreci her mesajı alıcıya İKİ KEZ yazardı."""
    from services.message.realtime.manager import manager
    from services.message.routers import ws

    await manager.ekle(MERT, sahte_soket)
    try:
        await ws.teslim_et(MERT, {"type": "message.new", "_kaynak": ws.SUREC_ID})
        assert sahte_soket.gelen == [], "kendi duyurumuz teslim edilmemeli"

        await ws.teslim_et(MERT, {"type": "message.new", "_kaynak": "baska-surec"})
        assert len(sahte_soket.gelen) == 1, "baska replica'nin duyurusu teslim edilmeli"
    finally:
        await manager.cikar(MERT, sahte_soket)


async def test_token_alt_protokolden_okunur():
    """Token QUERY STRING'de değil `Sec-WebSocket-Protocol` başlığında taşınır.

    Sebep: URL'ler proxy ve erişim loglarına düşer; oraya token yazmak onu diske
    yazmaktır. Geçersiz/eksik başlıkta çözümleme None döner ve uç bağlantıyı
    1008 (politika ihlali) ile kapatır."""
    from shared.config import BaseConfig
    from shared.jwt_utils import decode_access_token
    from services.message.routers import ws

    class SahteWS:
        def __init__(self, protokol):
            self.headers = {"sec-websocket-protocol": protokol} if protokol else {}

    assert ws._token_cikar(SahteWS(None)) is None
    assert ws._token_cikar(SahteWS("bearer, abc.def.ghi")) == "abc.def.ghi"
    assert ws._token_cikar(SahteWS("sadece-metin")) is None

    # Uydurma token çözülemez → uç bağlantıyı kabul etmez.
    assert decode_access_token("abc.def.ghi", BaseConfig) is None


async def test_baglanti_sayaci(sahte_soket):
    """ConnectionManager: aynı kullanıcının birden çok cihazı olabilir."""
    from services.message.realtime.manager import manager

    ikinci = type(sahte_soket)()
    ilk_mi = await manager.ekle(ELIF, sahte_soket)
    ikinci_mi = await manager.ekle(ELIF, ikinci)
    try:
        assert ilk_mi is True, "ilk baglanti abonelik acmali"
        assert ikinci_mi is False, "ikinci baglanti yeni abonelik acmamali"
        assert manager.bagli_mi(ELIF)

        gonderilen = await manager.gonder(ELIF, {"type": "ping"})
        assert gonderilen == 2, "her iki cihaza da yazilmali"
    finally:
        son_mu = await manager.cikar(ELIF, sahte_soket)
        assert son_mu is False
        son_mu = await manager.cikar(ELIF, ikinci)
        assert son_mu is True, "son baglanti kapaninca abonelik birakilmali"
    assert not manager.bagli_mi(ELIF)
