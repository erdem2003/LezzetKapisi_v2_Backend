"""
Test raporu 2026-11-24 #4 — KVKK / Kullanım Koşulları onayı sunucuda kayıt altına alınır.
"""

PASSWORD = "gizli123"


async def _onaylar(email: str):
    from services.auth import db
    return await db.get_pool().fetch(
        """SELECT o.belge, o.surum FROM yasal_onaylar o
           JOIN credentials c ON c.id = o.credential_id
           WHERE c.email = $1 ORDER BY o.belge""",
        email,
    )


async def test_kayit_onaylari_saklar(auth_client, sent_mails):
    email = "onay-kayit@ornek.com"
    r = await auth_client.post("/auth/register", json={
        "email": email, "password": PASSWORD, "role": "user",
        "onaylar": [{"belge": "kvkk", "surum": "2026-10-09"},
                    {"belge": "kullanim", "surum": "2026-10-09"}],
    })
    assert r.status_code == 201, r.text
    satirlar = await _onaylar(email)
    assert [(s["belge"], s["surum"]) for s in satirlar] == [
        ("kullanim", "2026-10-09"), ("kvkk", "2026-10-09"),
    ]


async def test_onaysiz_eski_istemci_kirilmaz(auth_client, sent_mails):
    email = "onay-eski@ornek.com"
    r = await auth_client.post("/auth/register",
                               json={"email": email, "password": PASSWORD, "role": "user"})
    assert r.status_code == 201, r.text
    assert await _onaylar(email) == []


async def test_bilinmeyen_belge_reddedilir(auth_client, sent_mails):
    r = await auth_client.post("/auth/register", json={
        "email": "onay-gecersiz@ornek.com", "password": PASSWORD, "role": "user",
        "onaylar": [{"belge": "reklam", "surum": "1"}],
    })
    assert r.status_code == 422
