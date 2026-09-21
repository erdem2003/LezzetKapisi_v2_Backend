"""
Faz 6 #57/#58 — /business-api/admin/* rol kontrolü.

require_role("admin") ile korunan uçlar: admin olmayan (user/business) rolde 403,
admin rolünde 200/204 döner. `br.list_reports`/`br.resolve_report` (#3'ten) ve
`br.duygu_haritasi` (#58) kendi başlarına ayrı testlerde dolaylı sınanıyor; burada
yalnız YETKİ katmanı sınanıyor (kod-denetci bulgusu: bu katmanın hiç testi yoktu).
"""

from uuid import uuid4


async def test_user_rolu_moderasyon_kuyrugunu_goremez(business_client, auth_header):
    resp = await business_client.get(
        "/business-api/admin/reports",
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 403


async def test_business_rolu_rapor_cozemez(business_client, auth_header):
    resp = await business_client.post(
        f"/business-api/admin/reports/{uuid4()}/resolve",
        json={"status": "reviewed"},
        headers=auth_header(uuid4(), "business"),
    )
    assert resp.status_code == 403


async def test_user_rolu_duygu_haritasini_goremez(business_client, auth_header):
    resp = await business_client.get(
        "/business-api/admin/duygu-haritasi",
        params={"sehir": "06"},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 403


async def test_admin_rolu_moderasyon_kuyrugunu_gorur(business_client, auth_header):
    resp = await business_client.get(
        "/business-api/admin/reports",
        headers=auth_header(uuid4(), "admin"),
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_admin_rolu_duygu_haritasini_gorur(business_client, auth_header):
    resp = await business_client.get(
        "/business-api/admin/duygu-haritasi",
        params={"sehir": "06"},
        headers=auth_header(uuid4(), "admin"),
    )
    assert resp.status_code == 200
    assert resp.json() == []
