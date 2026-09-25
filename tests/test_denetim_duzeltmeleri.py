"""
Güvenlik/tutarlılık denetimi (2026-09-25) — çekiliş ve sayaç düzeltmelerinin regresyon testleri.

  C1 — çekiliş sonucu tek transaction: kupon yazımı patlarsa hiçbir şey yazılmaz, tekrar çekilebilir
  C3 — hesap silinince ÇEKİLMİŞ çekilişin kanıtı bozulmaz
  D1 — yorum düzenlemek etiket sayacını şişirmez
  D2 — aynı yoruma çift silme sayacı iki kez düşürmez
"""

import asyncio
from uuid import uuid4

import pytest

from tests.test_cekilis_dogrulama import (  # noqa: F401  (fixture'lar pytest için içe aktarılır)
    LAT, LNG, cekilis_ac, cekilis_ac_ve_kazandir, isletme_olustur, katil, sahte_menu_ozet,
)


# ---------------------------------------------------------------------------
# C1 — tek transaction
# ---------------------------------------------------------------------------
async def test_kupon_yazimi_patlarsa_cekilis_yarida_kalmaz(
    business_client, auth_header, internal_headers, sahte_menu_ozet, monkeypatch,
):
    from services.business.repository import cekilis_repo as cr
    from services.business import db

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]
    uid = uuid4()
    assert (await katil(business_client, auth_header, cekilis_id, uid)).status_code == 200

    gercek = cr.create_coupons

    async def patla(*a, **k):
        raise RuntimeError("DB kesildi")

    monkeypatch.setattr(cr, "create_coupons", patla)
    with pytest.raises(RuntimeError):
        await business_client.post(f"/business-api/internal/cekilisler/{cekilis_id}/cek",
                                   headers=internal_headers)

    # Eskiden burada durum 'cekildi' + 0 kupon kalıyordu ve kurtarma yolu yoktu.
    satir = await db.get_pool().fetchrow(
        "SELECT durum, seed_aciklandi FROM cekilisler WHERE cekilis_id = $1", cekilis_id)
    assert satir["durum"] == "katilima_acik"
    assert satir["seed_aciklandi"] is None

    monkeypatch.setattr(cr, "create_coupons", gercek)
    r = await business_client.post(f"/business-api/internal/cekilisler/{cekilis_id}/cek",
                                   headers=internal_headers)
    assert r.status_code == 200 and r.json()["kazananlar"] == [str(uid)]
    kupon = await db.get_pool().fetchval(
        "SELECT count(*) FROM cekilis_kuponlar WHERE cekilis_id = $1", cekilis_id)
    assert kupon == 1


# ---------------------------------------------------------------------------
# C3 — hesap silme kanıtı bozmaz
# ---------------------------------------------------------------------------
async def test_kazanan_hesabini_silince_dogrulama_ayni_kalir(
    business_client, auth_header, internal_headers, sahte_menu_ozet,
):
    from services.business import db
    from services.business.repository import businesses_repo as br

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id, kazanan = await cekilis_ac_ve_kazandir(
        business_client, auth_header, internal_headers, bid, menu_id, sahte_menu_ozet)

    once = (await business_client.get(f"/business-api/cekilisler/{cekilis_id}/dogrula",
                                      headers=auth_header(uuid4(), "user"))).json()
    await br.delete_business_data(db.get_pool(), kazanan, uuid4())      # KVKK hesap silme
    sonra = (await business_client.get(f"/business-api/cekilisler/{cekilis_id}/dogrula",
                                       headers=auth_header(uuid4(), "user"))).json()

    # Eskiden katılım + kupon silindiği için liste boşalıyor, çekiliş hileli görünüyordu.
    assert sonra == once


async def test_acik_cekilis_katilimi_hesap_silinince_gider(
    business_client, auth_header, sahte_menu_ozet,
):
    from services.business import db
    from services.business.repository import businesses_repo as br

    bid, menu_id = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    sahte_menu_ozet(menu_id, bid)
    cekilis_id = (await cekilis_ac(business_client, auth_header, bid, menu_id, sahte_menu_ozet)).json()["cekilis_id"]
    uid = uuid4()
    await katil(business_client, auth_header, cekilis_id, uid)
    await br.delete_business_data(db.get_pool(), uid, uuid4())
    kalan = await db.get_pool().fetchval(
        "SELECT count(*) FROM cekilis_katilimlar WHERE user_id = $1", uid)
    assert kalan == 0


# ---------------------------------------------------------------------------
# D1 / D2 — yorum sayaçları
# ---------------------------------------------------------------------------
async def _yorumlu_isletme(client, auth_header):
    bid, yazar = uuid4(), uuid4()
    await isletme_olustur(client, auth_header, bid)
    r = await client.post(f"/business-api/businesses/{bid}/comment",
                          json={"comment": "ilk metin", "latitude": LAT, "longitude": LNG},
                          headers=auth_header(yazar, "user"))
    assert r.status_code == 201, r.text
    return bid, yazar, r.json()["comment_id"]


async def _etiketler(bid):
    from services.business import db
    return list(await db.get_pool().fetchval(
        "SELECT labels FROM business_stats WHERE business_id = $1", bid))


async def test_yorum_duzenlemek_etiket_sayacini_sisirmez(business_client, auth_header):
    from services.business import db
    from services.business.repository import businesses_repo as br

    bid, yazar, cid = await _yorumlu_isletme(business_client, auth_header)
    await br.classify_comment(db.get_pool(), cid, [2])          # "hijyen" benzeri etiket
    assert (await _etiketler(bid))[2] == 1

    for i in range(3):                                          # yazar 3 kez düzenler
        r = await business_client.patch(f"/business-api/comments/{cid}",
                                        json={"comment": f"yeni metin {i}"},
                                        headers=auth_header(yazar, "user"))
        assert r.status_code == 200, r.text
        await br.classify_comment(db.get_pool(), cid, [2])      # NLP yeniden sınıflandırır

    # Eskiden 4 olurdu (1 + her düzenlemede +1).
    assert (await _etiketler(bid))[2] == 1


async def test_cift_silme_sayaci_iki_kez_dusurmez(business_client, auth_header):
    from services.business import db
    from services.business.repository import businesses_repo as br

    bid, yazar, cid = await _yorumlu_isletme(business_client, auth_header)
    # İkinci yorum: sayaç 2 olsun ki çift düşüşte 0'a sıkışma sonucu gizlemesin.
    await business_client.post(f"/business-api/businesses/{bid}/comment",
                               json={"comment": "ikinci", "latitude": LAT, "longitude": LNG},
                               headers=auth_header(uuid4(), "user"))
    await br.classify_comment(db.get_pool(), cid, [5])
    await asyncio.gather(
        br.delete_comment(db.get_pool(), cid, bid),
        br.delete_comment(db.get_pool(), cid, bid),
    )
    adet = await db.get_pool().fetchval(
        "SELECT count_comments FROM business_stats WHERE business_id = $1", bid)
    assert adet == 1
    assert (await _etiketler(bid))[5] == 0                      # silinen yorumun etiketi de düştü
