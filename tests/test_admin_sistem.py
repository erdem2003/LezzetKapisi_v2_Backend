"""
Faz 9 · F5 — sistem sağlığı + DLQ yönetimi.

Gerçek kuyruk Redis'i (test DB'si, 6380/1) — test_dlq.py ile aynı gerekçe; kapalıysa atlanır.
  - /sistem: servisler yanıt vermiyorsa "yanit_yok", auth kendi DB'sini sorar, kuyruk özeti gelir.
  - DLQ yeniden dene: maskeli (`***`) iş DLQ'da kalır, diğeri ana stream'e döner (dlq_* atılmış).
  - Temizle: DLQ boşalır; iki karar da denetime düşer. Bilinmeyen stream 404.
"""

from uuid import uuid4

import pytest
import pytest_asyncio

from shared.event_bus import STREAM_PRICE, dlq_name

QUEUE_URL = "redis://localhost:6380/1"


@pytest_asyncio.fixture
async def kuyruk():
    from shared import event_bus
    await event_bus.init_queue(QUEUE_URL)
    r = event_bus.get_queue()
    try:
        await r.ping()
    except Exception:
        await event_bus.close_queue()
        pytest.skip("Kuyruk Redis'i (localhost:6380) çalışmıyor.")
    await r.delete(STREAM_PRICE, dlq_name(STREAM_PRICE))
    yield r
    await r.delete(STREAM_PRICE, dlq_name(STREAM_PRICE))
    await event_bus.close_queue()


@pytest.fixture
def denetim_kutusu(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(admin_id, islem, hedef_tur, hedef_id, ayrinti=None):
        kutu.append((islem, hedef_id, ayrinti))

    monkeypatch.setattr(eb, "denetim_kaydi", sahte)
    return kutu


async def test_sistem_ozeti(auth_client, auth_header, kuyruk, monkeypatch):
    from services.auth.config import settings
    for alan in ("user", "business", "menu", "message", "media", "chatbot"):
        monkeypatch.setattr(settings, f"{alan}_service_url", "http://127.0.0.1:9")   # kapalı port
    await kuyruk.xadd(dlq_name(STREAM_PRICE), {"type": "x", "dlq_hata": "E"})
    r = await auth_client.get("/auth/admin/sistem", headers=auth_header(uuid4(), "admin"))
    assert r.status_code == 200
    d = r.json()
    durumlar = {s["servis"]: s["durum"] for s in d["servisler"]}
    assert durumlar["auth"] == "ayakta" and durumlar["business"] == "yanit_yok"
    fiyat = next(k for k in d["kuyruklar"] if k["stream"] == STREAM_PRICE)
    assert fiyat["dlq"] == 1


async def test_dlq_yeniden_dene_ve_temizle(auth_client, auth_header, kuyruk, denetim_kutusu):
    dlq = dlq_name(STREAM_PRICE)
    await kuyruk.xadd(dlq, {"type": "price.changed", "target_id": "m1",
                            "dlq_hata": "HTTPError", "dlq_deneme": "5"})
    await kuyruk.xadd(dlq, {"type": "gizli", "code": "***", "dlq_hata": "E"})
    admin = auth_header(uuid4(), "admin")

    liste = (await auth_client.get(f"/auth/admin/dlq/{STREAM_PRICE}", headers=admin)).json()
    assert sorted(x["yeniden_denenebilir"] for x in liste) == [False, True]

    r = await auth_client.post(f"/auth/admin/dlq/{STREAM_PRICE}/yeniden-dene", headers=admin)
    assert r.json() == {"tasinan": 1, "atlanan": 1}
    geri = await kuyruk.xrange(STREAM_PRICE)
    assert [f for _, f in geri] == [{"type": "price.changed", "target_id": "m1"}]
    assert await kuyruk.xlen(dlq) == 1

    r = await auth_client.post(f"/auth/admin/dlq/{STREAM_PRICE}/temizle", headers=admin)
    assert r.json() == {"silinen": 1} and await kuyruk.xlen(dlq) == 0
    assert [k[0] for k in denetim_kutusu] == ["dlq_yeniden_dene", "dlq_temizle"]

    r = await auth_client.post("/auth/admin/dlq/baska:anahtar/temizle", headers=admin)
    assert r.status_code == 404
    r = await auth_client.post(f"/auth/admin/dlq/{STREAM_PRICE}/temizle",
                               headers=auth_header(uuid4(), "user"))
    assert r.status_code == 403
