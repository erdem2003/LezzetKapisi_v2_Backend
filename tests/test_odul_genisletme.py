"""2026-12-01 ödüllü reklam genişletmesi: fotoğrafla arama kotası, karar turu ve menü yorum analizi.

Mevcut ödül sistemi (tests/test_odul.py) değişmeden kalır; burada yalnız yeni türler sınanır:
  - foto_ara / karar: kota dolunca 429 + X-Odul-Mumkun, reklamdan sonra bonus harcanır.
  - muaf_rol: işletme hesabı (menü fotoğrafı doğrulaması) kullanıcı kotasına takılmaz.
  - menu_analizi: kilitliyken 403 + X-Odul-Gerekli, ödülden sonra 200; kilit kişiye/menüye özel.
"""
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI

from shared import odul
from shared.ratelimit import rate_limit
from tests.test_menu_internal import KOFTE, urun_ekle
from tests.test_odul import _talep, cache_acik, talep_acik  # noqa: F401  (fixture'lar)


def _mini_app() -> FastAPI:
    app = FastAPI()

    @app.get("/foto", dependencies=[Depends(rate_limit(
        "foto_ara", limit=1, window_s=60, muaf_rol=("business", "employee", "admin")))])
    async def foto():
        return {"ok": True}

    @app.get("/karar", dependencies=[Depends(rate_limit("karar_create", limit=1, window_s=60))])
    async def karar():
        return {"ok": True}

    return app


@pytest.mark.parametrize("yol,tur,bonus", [("/foto", "foto_ara", 5), ("/karar", "karar", 10)])
async def test_yeni_kapsamlar_odulle_asilir(auth_header, cache_acik, yol, tur, bonus):  # noqa: F811
    sub = uuid4()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_mini_app()),
                                 base_url="http://test") as c:
        h = auth_header(sub)
        assert (await c.get(yol, headers=h)).status_code == 200
        red = await c.get(yol, headers=h)
        assert red.status_code == 429 and red.headers.get("X-Odul-Mumkun") == "1"

        assert await odul.hak_ver(str(sub), tur, None, f"genis-{tur}-1") is True
        gecti = await c.get(yol, headers=h)
        assert gecti.status_code == 200
        assert gecti.headers.get("X-Odul-Bonus") == str(bonus - 1)


async def test_isletme_foto_kotasina_takilmaz(auth_header, cache_acik):  # noqa: F811
    isletme = uuid4()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_mini_app()),
                                 base_url="http://test") as c:
        h = auth_header(isletme, "business")
        assert [(await c.get("/foto", headers=h)).status_code for _ in range(4)] == [200] * 4


async def test_menu_analizi_kilitliyken_403_odulden_sonra_200(
    menu_client, user_client, auth_header, cache_acik, talep_acik  # noqa: F811
):
    menu_id = await urun_ekle(menu_client, auth_header, uuid4(), ad="Analiz köfte", fiyat=150, kategori=KOFTE)
    musteri = uuid4()
    yol = f"/menu-api/menu/{menu_id}/yorum-analizi"

    kilitli = await menu_client.get(yol, headers=auth_header(musteri))
    assert kilitli.status_code == 403
    assert kilitli.headers.get("X-Odul-Gerekli") == "menu_analizi"

    r = await user_client.post("/user-api/odul/talep",
                               json=_talep("menu_analizi", hedef=menu_id), headers=auth_header(musteri))
    assert r.status_code == 200 and r.json()["verildi"] is True

    acik = await menu_client.get(yol, headers=auth_header(musteri))
    assert acik.status_code == 200
    veri = acik.json()
    assert veri["menu_id"] == str(menu_id) and veri["hafta"] == 8
    assert isinstance(veri["label_trend"], list)
    assert veri["acik_bitis"].endswith("+03:00")

    assert (await menu_client.get(yol, headers=auth_header(uuid4()))).status_code == 403


async def test_menu_analizi_olmayan_menu_404(menu_client, auth_header, cache_acik):  # noqa: F811
    r = await menu_client.get(f"/menu-api/menu/{uuid4()}/yorum-analizi", headers=auth_header(uuid4()))
    assert r.status_code == 404


async def test_menu_analizi_hedefsiz_422(user_client, auth_header, cache_acik, talep_acik):  # noqa: F811
    r = await user_client.post("/user-api/odul/talep", json=_talep("menu_analizi"),
                               headers=auth_header(uuid4()))
    assert r.status_code == 422


def test_custom_data_menu_analizi():
    mid = uuid4()
    assert odul.custom_data_coz(f"menu_analizi:{mid}") == ("menu_analizi", str(mid))
    assert odul.custom_data_coz("menu_analizi:bozuk") is None
    assert odul.custom_data_coz("foto_ara") == ("foto_ara", None)


async def test_durum_bugun_toplam_her_odulde_artar(user_client, auth_header, cache_acik, talep_acik):  # noqa: F811
    """SSV modunda mobil ödülün geldiğini durumun değişmesinden anlar; kilit türleri başka alan değiştirmez."""
    sub, mid = uuid4(), uuid4()
    h = auth_header(sub)
    once = (await user_client.get("/user-api/odul/durum", headers=h)).json()
    await user_client.post("/user-api/odul/talep", json=_talep("menu_analizi", hedef=mid), headers=h)
    await user_client.post("/user-api/odul/talep", json=_talep("foto_ara"), headers=h)
    sonra = (await user_client.get("/user-api/odul/durum", headers=h)).json()
    assert sonra["bugun_toplam"] == once["bugun_toplam"] + 2
    assert sonra["foto_ara"]["bonus"] == 5
