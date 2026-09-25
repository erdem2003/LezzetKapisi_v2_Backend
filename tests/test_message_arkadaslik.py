"""
Message servisi — arkadaşlık kuralları (F2).

Bu depoda test edilmeye değer görülen dört şeyden üçü burada: YETKİ (401/403),
İDEMPOTENTLİK (aynı kabul iki kez) ve AKIŞIN KENDİSİ (istek → kabul → arkadaş).
Dördüncüsü (internal token) de arkadaş id listesi ucunda sınanıyor.

Ayrıca ürünün en ince kuralı burada korunuyor: **sessiz filtre**. Arkadaşlıktan
çıkarılan kişi istek göndermeye devam edebilir (201 alır) ama alıcı onu GÖRMEZ.
"""

from uuid import uuid4

import pytest

ELIF = str(uuid4())
MERT = str(uuid4())
ZEYNEP = str(uuid4())


async def _istek_gonder(client, auth_header, kimden, kime, beklenen=201):
    resp = await client.post(
        "/message-api/friends/requests",
        json={"to_user": kime},
        headers=auth_header(kimden, role="user"),
    )
    assert resp.status_code == beklenen, resp.text
    return resp


async def _arkadas_yap(client, auth_header, a, b):
    """a → b istek, b kabul. Kurulan arkadaşlığı döner."""
    istek = await _istek_gonder(client, auth_header, a, b)
    rid = istek.json()["request_id"]
    kabul = await client.post(
        f"/message-api/friends/requests/{rid}/accept", headers=auth_header(b, role="user")
    )
    assert kabul.status_code == 200, kabul.text
    return rid


# ---------------------------------------------------------------------------
# Yetki
# ---------------------------------------------------------------------------
async def test_tokensiz_istek_401(message_client):
    """Kimliksiz kimse arkadaş listesi göremez."""
    resp = await message_client.get("/message-api/friends")
    assert resp.status_code == 401


async def test_isletme_hesabi_arkadas_edinemez(message_client, auth_header):
    """role=business için arkadaşlık yok: işletme yalnızca kendisine açılan sohbete cevap verir."""
    resp = await message_client.get(
        "/message-api/friends", headers=auth_header(str(uuid4()), role="business")
    )
    assert resp.status_code == 403


async def test_internal_uc_tokensiz_403(message_client):
    """Arkadaş id listesi iç uçtur: internal token olmadan açılmaz."""
    resp = await message_client.get(f"/message-api/internal/friends/{ELIF}")
    assert resp.status_code == 403


async def test_internal_uc_tokenla_calisir(message_client, auth_header, internal_headers):
    """Business servisi bu uçtan arkadaş id'lerini alır (cross-DB JOIN yerine id taşıma)."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)

    resp = await message_client.get(
        f"/message-api/internal/friends/{ELIF}", headers=internal_headers
    )
    assert resp.status_code == 200
    assert resp.json()["friend_ids"] == [MERT]


# ---------------------------------------------------------------------------
# Akış
# ---------------------------------------------------------------------------
async def test_istek_kabul_akisi(message_client, auth_header):
    """istek → gelen listede görünür → kabul → iki taraf da arkadaş."""
    istek = await _istek_gonder(message_client, auth_header, ELIF, MERT)
    rid = istek.json()["request_id"]

    gelen = await message_client.get(
        "/message-api/friends/requests?yon=gelen", headers=auth_header(MERT, role="user")
    )
    assert [r["request_id"] for r in gelen.json()] == [rid]

    kabul = await message_client.post(
        f"/message-api/friends/requests/{rid}/accept", headers=auth_header(MERT, role="user")
    )
    assert kabul.status_code == 200

    for kim, arkadasi in ((ELIF, MERT), (MERT, ELIF)):
        liste = await message_client.get("/message-api/friends", headers=auth_header(kim, role="user"))
        assert [r["user_id"] for r in liste.json()] == [arkadasi], f"{kim} icin liste yanlis"


async def test_ayni_istek_iki_kez_kabul_edilemez(message_client, auth_header):
    """İdempotentlik: ikinci kabul 404 — arkadaşlık tek satır, sayaç şişmez."""
    rid = await _arkadas_yap(message_client, auth_header, ELIF, MERT)

    tekrar = await message_client.post(
        f"/message-api/friends/requests/{rid}/accept", headers=auth_header(MERT, role="user")
    )
    assert tekrar.status_code == 404


async def test_karsilikli_istek_tek_arkadasliga_doner(message_client, auth_header):
    """İki kişi aynı anda istek gönderirse ikinci istek, birincisini KABUL eder.

    Aksi hâlde iki bekleyen istek oluşur ve ikisi de 'kabul et' bekler — kullanıcı
    neyi kabul edeceğini bilemez."""
    await _istek_gonder(message_client, auth_header, ELIF, MERT)
    await _istek_gonder(message_client, auth_header, MERT, ELIF)   # 201 ama kabul olarak

    liste = await message_client.get("/message-api/friends", headers=auth_header(ELIF, role="user"))
    assert [r["user_id"] for r in liste.json()] == [MERT]


async def test_kendine_istek_gonderilemez(message_client, auth_header):
    await _istek_gonder(message_client, auth_header, ELIF, ELIF, beklenen=422)


async def test_zaten_arkadasa_istek_409(message_client, auth_header):
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    await _istek_gonder(message_client, auth_header, ELIF, MERT, beklenen=409)


async def test_ayni_kisiye_ikinci_bekleyen_istek_409(message_client, auth_header):
    await _istek_gonder(message_client, auth_header, ELIF, ZEYNEP)
    await _istek_gonder(message_client, auth_header, ELIF, ZEYNEP, beklenen=409)


async def test_reddedilen_istek_yeniden_gonderilebilir(message_client, auth_header):
    """Ret kalıcı bir yasak değildir: kayıt saklanır, yeni istek yazılabilir."""
    istek = await _istek_gonder(message_client, auth_header, ELIF, MERT)
    rid = istek.json()["request_id"]

    red = await message_client.post(
        f"/message-api/friends/requests/{rid}/reject", headers=auth_header(MERT, role="user")
    )
    assert red.status_code == 204

    await _istek_gonder(message_client, auth_header, ELIF, MERT)


async def test_gonderen_istegini_geri_cekebilir(message_client, auth_header):
    istek = await _istek_gonder(message_client, auth_header, ELIF, MERT)
    rid = istek.json()["request_id"]

    resp = await message_client.delete(
        f"/message-api/friends/requests/{rid}", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 204

    gelen = await message_client.get(
        "/message-api/friends/requests?yon=gelen", headers=auth_header(MERT, role="user")
    )
    assert gelen.json() == []


async def test_baskasinin_istegini_kabul_edemez(message_client, auth_header):
    """Yetki: isteği yalnızca ALICISI kabul edebilir."""
    istek = await _istek_gonder(message_client, auth_header, ELIF, MERT)
    rid = istek.json()["request_id"]

    resp = await message_client.post(
        f"/message-api/friends/requests/{rid}/accept", headers=auth_header(ZEYNEP, role="user")
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Çıkarma + sessiz filtre (ürünün en ince kuralı)
# ---------------------------------------------------------------------------
async def test_cikarilan_kisinin_istegi_sessizce_suzulur(message_client, auth_header):
    """Arkadaşlıktan çıkarılan kişi yeniden istek gönderir: 201 alır ama listede GÖRÜNMEZ.

    İki şeyi birden koruyoruz: taciz kapısı kapalı, "engellendin" bilgisi sızmıyor.
    """
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)

    cikar = await message_client.delete(
        f"/message-api/friends/{MERT}", headers=auth_header(ELIF, role="user")
    )
    assert cikar.status_code == 204

    # Mert yeniden istek gönderir — reddedilmiş gibi DAVRANILMAZ, 201 alır.
    await _istek_gonder(message_client, auth_header, MERT, ELIF)

    gelen = await message_client.get(
        "/message-api/friends/requests?yon=gelen", headers=auth_header(ELIF, role="user")
    )
    assert gelen.json() == [], "susturulmus kisinin istegi listede gorunmemeli"

    # Mert tarafında istek "gönderildi" olarak duruyor: engellendiğini anlamıyor.
    giden = await message_client.get(
        "/message-api/friends/requests?yon=giden", headers=auth_header(MERT, role="user")
    )
    assert len(giden.json()) == 1


async def test_filtre_kaldirilinca_istek_gorunur(message_client, auth_header):
    """Kullanıcı fikrini değiştirebilir: filtre kalkınca bekleyen istek geri gelir."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    await message_client.delete(f"/message-api/friends/{MERT}", headers=auth_header(ELIF, role="user"))
    await _istek_gonder(message_client, auth_header, MERT, ELIF)

    kaldir = await message_client.delete(
        f"/message-api/friends/filtre/{MERT}", headers=auth_header(ELIF, role="user")
    )
    assert kaldir.status_code == 204

    gelen = await message_client.get(
        "/message-api/friends/requests?yon=gelen", headers=auth_header(ELIF, role="user")
    )
    assert len(gelen.json()) == 1


async def test_arkadas_olmayani_cikaramaz(message_client, auth_header):
    resp = await message_client.delete(
        f"/message-api/friends/{ZEYNEP}", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "kur,beklenen",
    [
        ("yok", "yok"),
        ("giden", "istek_gonderildi"),
        ("gelen", "istek_geldi"),
        ("arkadas", "arkadas"),
    ],
)
async def test_iliski_durumu(message_client, auth_header, kur, beklenen):
    """Profil düğmesinin metni: dört durumun dördü de doğru raporlanmalı."""
    if kur == "giden":
        await _istek_gonder(message_client, auth_header, ELIF, MERT)
    elif kur == "gelen":
        await _istek_gonder(message_client, auth_header, MERT, ELIF)
    elif kur == "arkadas":
        await _arkadas_yap(message_client, auth_header, ELIF, MERT)

    resp = await message_client.get(
        f"/message-api/friends/durum/{MERT}", headers=auth_header(ELIF, role="user")
    )
    assert resp.json()["durum"] == beklenen
