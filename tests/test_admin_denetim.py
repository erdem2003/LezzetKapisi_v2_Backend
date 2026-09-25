"""
Faz 9 · F1 — admin denetim kaydı.

  - Admin kararı veren servis stream:audit'e iş bırakır (event'in şekli).
  - Auth'un iç ucu kaydı yazar; aynı kayit_id iki kez gelirse tek satır (at-least-once).
  - Admin GET /auth/admin/denetim ile görür; admin olmayan 403.
  - Audit worker: 4xx kalıcı (ACK), 5xx exception (retry).
"""

import json
from uuid import uuid4

import pytest


def _yakala(monkeypatch):
    from shared import event_bus as eb
    kutu = []

    async def sahte(stream, fields, **kw):
        if stream == eb.STREAM_AUDIT:
            kutu.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", sahte)
    return kutu


async def test_yorum_sikayeti_karari_denetime_duser(business_client, auth_header, monkeypatch):
    kutu = _yakala(monkeypatch)
    admin = uuid4()
    rapor = uuid4()
    r = await business_client.post(f"/business-api/admin/reports/{rapor}/resolve",
                                   json={"status": "removed"}, headers=auth_header(admin, "admin"))
    assert r.status_code == 204
    assert len(kutu) == 1
    olay = kutu[0]
    assert olay["type"] == "admin.karar" and olay["islem"] == "yorum_sikayeti_kaldirildi"
    assert olay["admin_id"] == str(admin) and olay["hedef_id"] == str(rapor)
    assert json.loads(olay["ayrinti"]) == {"karar": "removed"}


async def test_ic_uc_idempotent_ve_admin_gorur(auth_client, auth_header, internal_headers):
    admin = uuid4()
    kayit = {"type": "admin.karar", "kayit_id": str(uuid4()), "admin_id": str(admin),
             "islem": "askiya_al", "hedef_tur": "hesap", "hedef_id": "hedef-1",
             "ayrinti": json.dumps({"gun": 7})}
    for _ in range(2):                                   # çift teslim
        r = await auth_client.post("/auth/internal/denetim", json=kayit, headers=internal_headers)
        assert r.status_code == 204

    r = await auth_client.get("/auth/admin/denetim", headers=auth_header(admin, "admin"))
    assert r.status_code == 200
    satirlar = r.json()
    assert len(satirlar) == 1
    assert satirlar[0]["islem"] == "askiya_al" and satirlar[0]["ayrinti"] == {"gun": 7}

    filtreli = await auth_client.get("/auth/admin/denetim", params={"hedef_id": "yok"},
                                     headers=auth_header(admin, "admin"))
    assert filtreli.json() == []

    yasak = await auth_client.get("/auth/admin/denetim", headers=auth_header(uuid4(), "user"))
    assert yasak.status_code == 403


async def test_bozuk_kayit_422(auth_client, internal_headers):
    r = await auth_client.post("/auth/internal/denetim", json={"islem": "x"}, headers=internal_headers)
    assert r.status_code == 422


def test_worker_4xx_kalici_5xx_tekrar(monkeypatch):
    from workers.audit_worker import worker

    class Yanit:
        def __init__(self, kod):
            self.status_code, self.text = kod, ""

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

    kod = {"v": 422}
    monkeypatch.setattr(worker.requests, "post", lambda *a, **k: Yanit(kod["v"]))
    worker.handle({"type": "admin.karar"})               # 4xx → sessizce döner (ACK)
    kod["v"] = 503
    with pytest.raises(RuntimeError):
        worker.handle({"type": "admin.karar"})           # 5xx → retry
