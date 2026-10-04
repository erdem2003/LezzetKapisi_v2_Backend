"""
Sosyal akış (Figma akış-B · 2026-10-04) — GET /business-api/social/akis + /social/oneriler.

Sınanan kurallar:
  • akış yalnız ben + arkadaşlarımın GÖRÜNÜR yorumlarını taşır (yabancı ve kaldırılmış yok),
  • kart zengin gelir: yazarın yıldızı, fotoğraflar, doğrulama, etiket ADLARI, ilçe,
  • filtreler: kapsam=arkadaslar (ben hariç), dogrulanmis, yakınımda (PostGIS), yazar,
  • imleç sayfalaması aynı kartı iki kez vermez,
  • öneriler ben + arkadaşlarımı dışarıda bırakır.
Arkadaşlık message_db'de: istemci monkeypatch'lenir (test_message_sosyal ile aynı desen).
"""

from uuid import UUID, uuid4

import pytest_asyncio

from services.business import db

LAT, LNG = 39.9208, 32.8541          # Ankara
UZAK_LAT, UZAK_LNG = 38.4237, 27.1428  # İzmir

ELIF = str(uuid4())
MERT = str(uuid4())
YABANCI = str(uuid4())


@pytest_asyncio.fixture
def arkadaslar(monkeypatch):
    """ELIF'in tek arkadaşı MERT."""
    from services.business import message_client

    async def sahte(user_id):
        return [UUID(MERT)] if str(user_id) == ELIF else []

    monkeypatch.setattr(message_client, "arkadas_idleri", sahte)


async def _isletme(client, auth_header, lat=LAT, lng=LNG, ad="Akış Test Lokantası"):
    resp = await client.post(
        "/business-api/businesses",
        json={"business_name": ad, "city": "06", "latitude": lat, "longitude": lng,
              "profile_photo": "https://ornek/foto.jpg"},
        headers=auth_header(str(uuid4()), "business"),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["business_id"]


async def _yorum(client, auth_header, bid, kim, metin):
    resp = await client.post(f"/business-api/businesses/{bid}/comment", json={"comment": metin},
                             headers=auth_header(kim, role="user"))
    assert resp.status_code == 201, resp.text
    return resp.json()["comment_id"]


async def _akis(client, auth_header, **params):
    resp = await client.get("/business-api/social/akis", params=params,
                            headers=auth_header(ELIF, role="user"))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_akis_ben_ve_arkadaslarim_zengin_kart(business_client, auth_header, arkadaslar):
    bid = await _isletme(business_client, auth_header)
    await business_client.post(f"/business-api/businesses/{bid}/star", json={"star_value": 4.5},
                               headers=auth_header(MERT, role="user"))
    mert_cid = await _yorum(business_client, auth_header, bid, MERT, "Kuzu tandır kemikten ayrılıyor.")
    await _yorum(business_client, auth_header, bid, ELIF, "Ben de beğendim.")
    await _yorum(business_client, auth_header, bid, YABANCI, "Yabancının yorumu görünmemeli.")
    # NLP Worker + konum doğrulaması + fotoğraf işlenmiş gibi
    await db.get_pool().execute(
        """UPDATE business_comments SET classified = true, labels = ARRAY[3, 6],
                  verified_at_location = true, photo_urls = ARRAY['https://ornek/tabak.jpg']
            WHERE comment_id = $1""", UUID(mert_cid),
    )

    j = await _akis(business_client, auth_header)
    assert j["arkadas_sayisi"] == 1
    yazarlar = {o["user_id"] for o in j["ogeler"]}
    assert yazarlar == {ELIF, MERT}                     # yabancı yok
    kart = next(o for o in j["ogeler"] if o["comment_id"] == mert_cid)
    assert kart["star_value"] == 4.5
    assert kart["labels"] == ["porsiyon", "genel_olumlu"]
    assert kart["verified_at_location"] is True
    assert kart["photo_urls"] == ["https://ornek/tabak.jpg"]
    assert kart["business_name"] == "Akış Test Lokantası"
    assert kart["ben_miyim"] is False
    # Sınıflandırılmamış yorumun etiketi boş liste (null değil)
    assert next(o for o in j["ogeler"] if o["user_id"] == ELIF)["labels"] == []


async def test_kaldirilan_yorum_akista_ve_aktivitede_yok(business_client, auth_header, arkadaslar):
    bid = await _isletme(business_client, auth_header)
    cid = await _yorum(business_client, auth_header, bid, MERT, "Moderasyonla kaldırılacak.")
    await db.get_pool().execute(
        "UPDATE business_comments SET status = 'removed' WHERE comment_id = $1", UUID(cid))

    j = await _akis(business_client, auth_header)
    assert cid not in {o["comment_id"] for o in j["ogeler"]}
    # Aynı hata eski friend-activity ucunda da vardı (kaldırılan yorum metni sızıyordu).
    eski = await business_client.get("/business-api/social/friend-activity",
                                     headers=auth_header(ELIF, role="user"))
    assert "Moderasyonla kaldırılacak." not in {o["comment"] for o in eski.json()}


async def test_filtreler(business_client, auth_header, arkadaslar):
    yakin = await _isletme(business_client, auth_header)
    uzak = await _isletme(business_client, auth_header, UZAK_LAT, UZAK_LNG, "İzmir Şubesi")
    dogrulu = await _yorum(business_client, auth_header, yakin, MERT, "Doğrulanmış yakın yorum.")
    await _yorum(business_client, auth_header, uzak, MERT, "Uzak yorum.")
    benim = await _yorum(business_client, auth_header, yakin, ELIF, "Benim yorumum.")
    await db.get_pool().execute(
        "UPDATE business_comments SET verified_at_location = true WHERE comment_id = $1", UUID(dogrulu))

    arkadas = await _akis(business_client, auth_header, kapsam="arkadaslar")
    assert benim not in {o["comment_id"] for o in arkadas["ogeler"]}

    sadece_dogru = await _akis(business_client, auth_header, dogrulanmis="true")
    assert [o["comment_id"] for o in sadece_dogru["ogeler"]] == [dogrulu]

    yakinda = await _akis(business_client, auth_header, lat=LAT, lng=LNG)
    assert {o["business_id"] for o in yakinda["ogeler"]} == {yakin}

    tek = await _akis(business_client, auth_header, yazar=ELIF)
    assert {o["user_id"] for o in tek["ogeler"]} == {ELIF}
    # Arkadaş olmayan birinin akışı bu uçtan okunamaz.
    assert (await _akis(business_client, auth_header, yazar=YABANCI))["ogeler"] == []


async def test_imlec_sayfalamasi_tekrarsiz(business_client, auth_header, arkadaslar):
    bid = await _isletme(business_client, auth_header)
    for i in range(5):
        await _yorum(business_client, auth_header, bid, MERT, f"Yorum {i}")

    ilk = await _akis(business_client, auth_header, limit=3)
    assert len(ilk["ogeler"]) == 3 and ilk["sonraki"]
    ikinci = await _akis(business_client, auth_header, limit=3, once=ilk["sonraki"])
    ids1 = {o["comment_id"] for o in ilk["ogeler"]}
    ids2 = {o["comment_id"] for o in ikinci["ogeler"]}
    assert len(ids2) == 2 and not ids1 & ids2
    assert ikinci["sonraki"] is None


async def test_oneriler_ben_ve_arkadaslarimi_haric_tutar(business_client, auth_header, arkadaslar):
    bid = await _isletme(business_client, auth_header)
    for kim in (YABANCI, YABANCI, MERT, ELIF):
        await _yorum(business_client, auth_header, bid, kim, "Öneri sayımı için yorum.")

    resp = await business_client.get("/business-api/social/oneriler",
                                     headers=auth_header(ELIF, role="user"))
    assert resp.status_code == 200
    ids = [o["user_id"] for o in resp.json()]
    assert YABANCI in ids and MERT not in ids and ELIF not in ids
    assert next(o for o in resp.json() if o["user_id"] == YABANCI)["yorum_sayisi"] >= 2


async def test_isletme_hesabi_akisi_cagiramaz(business_client, auth_header, arkadaslar):
    resp = await business_client.get("/business-api/social/akis",
                                     headers=auth_header(str(uuid4()), role="business"))
    assert resp.status_code == 403
