"""
#51 — çekiliş yanıtlarında katılımcı sayısı (`katilimci_sayisi`).

Mobil Keşfet'teki canlı çekiliş kartı ve fırsat hikâyesi "48 kişi katıldı" gösterir.
Sayı; akış, yakınımdaki, işletmenin aktif çekilişleri ve detay uçlarının HEPSİNDE aynı
olmalı — kart bir uçtan, hikâye başka bir uçtan beslenebiliyor. Yalnız SAYI döner;
katılanların kimliği bu yanıtlarda yok.
"""

from uuid import uuid4

from tests.test_cekilis_katildiklarim import (  # noqa: F401  (sahte_menu_ozet fixture'ı)
    LAT, LNG, cekilis_ac, isletme_olustur, katil, sahte_menu_ozet,
)


async def _dort_uctan_sayi(client, auth_header, bid, cekilis_id) -> dict[str, int]:
    """Aynı çekilişin sayısını dört uçtan okur."""
    uid = uuid4()
    h = auth_header(uid, "user")

    def bul(liste):
        return next(c for c in liste if c["cekilis_id"] == cekilis_id)

    feed = await client.get("/business-api/cekilisler/feed?limit=50", headers=h)
    yakin = await client.get(
        f"/business-api/cekilisler/yakinimdaki?lat={LAT}&lng={LNG}&radius_m=5000&limit=50", headers=h,
    )
    isletme = await client.get(f"/business-api/businesses/{bid}/cekilisler", headers=h)
    detay = await client.get(f"/business-api/cekilisler/{cekilis_id}", headers=h)
    for r in (feed, yakin, isletme, detay):
        assert r.status_code == 200, r.text
    return {
        "feed": bul(feed.json())["katilimci_sayisi"],
        "yakinimdaki": bul(yakin.json())["katilimci_sayisi"],
        "isletme": bul(isletme.json())["katilimci_sayisi"],
        "detay": detay.json()["katilimci_sayisi"],
    }


async def test_yeni_cekiliste_sayi_sifir(business_client, auth_header, sahte_menu_ozet):
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid, business_name="Sayı Lokantası")
    acilis = await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)
    assert acilis.status_code == 201, acilis.text
    assert acilis.json()["katilimci_sayisi"] == 0
    sayilar = await _dort_uctan_sayi(business_client, auth_header, bid, acilis.json()["cekilis_id"])
    assert set(sayilar.values()) == {0}, sayilar


async def test_katilim_sayisi_dort_uca_da_yansir(business_client, auth_header, sahte_menu_ozet):
    """İki kişi katılır → dört uç da 2 der. Aynı kişinin ikinci katılımı sayıyı artırmaz."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid, business_name="Kalabalık Lokanta")
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]
    u1, u2 = uuid4(), uuid4()
    assert (await katil(business_client, auth_header, cekilis_id, u1)).status_code == 200
    assert (await katil(business_client, auth_header, cekilis_id, u2)).status_code == 200
    await katil(business_client, auth_header, cekilis_id, u1)   # tekrar → 409, sayı değişmez

    sayilar = await _dort_uctan_sayi(business_client, auth_header, bid, cekilis_id)
    assert set(sayilar.values()) == {2}, sayilar


async def test_isletme_kendi_listesinde_de_sayiyi_gorur(business_client, auth_header, sahte_menu_ozet):
    """İşletme panelindeki "Çekilişlerim" de aynı sayıyı taşır."""
    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid, business_name="Panel Lokantası")
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]
    assert (await katil(business_client, auth_header, cekilis_id, uuid4())).status_code == 200
    mine = await business_client.get("/business-api/cekilisler/mine", headers=auth_header(bid, "business"))
    assert mine.status_code == 200, mine.text
    kayit = next(c for c in mine.json() if c["cekilis_id"] == cekilis_id)
    assert kayit["katilimci_sayisi"] == 1
