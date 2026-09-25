"""
Message servisi — sohbet kuralları (F3).

Korunan dört kural:
  1. Arkadaş olmayan dm açamaz; arkadaşlık bozulunca yeni mesaj yazılamaz.
  2. İşletme sohbetini YALNIZCA kullanıcı açar (işletme ilk mesajı atamaz).
  3. İşletme mesajlaşmayı kapatabilir; engellediği kullanıcı yazamaz.
  4. Sohbetin tarafı olmayan hiçbir şey göremez (404 — "var" bilgisi bile sızmaz).

`business_client.mesajlasma_ayari` monkeypatch'lenir: business servisi burada
ayakta değil ve testin konusu HTTP değil, KURAL.
"""

from uuid import uuid4

import pytest
import pytest_asyncio

ELIF = str(uuid4())
MERT = str(uuid4())
ZEYNEP = str(uuid4())
ISLETME = str(uuid4())


@pytest_asyncio.fixture(autouse=True)
def isletme_acik(monkeypatch):
    """Varsayılan: işletme mesajlaşmaya açık. Kapalı senaryosu testinde ezilir."""
    from services.message import business_client

    async def sahte(business_id):
        return {"business_id": str(business_id), "messaging_enabled": True,
                "business_name": "Test Ocakbasi"}

    monkeypatch.setattr(business_client, "mesajlasma_ayari", sahte)
    # conversations router modülü `business_client`i modül olarak import ediyor,
    # bu yüzden attribute'u ezmek her iki yol için de yeterli.
    return sahte


async def _arkadas_yap(client, auth_header, a, b):
    istek = await client.post(
        "/message-api/friends/requests", json={"to_user": b}, headers=auth_header(a, role="user")
    )
    rid = istek.json()["request_id"]
    await client.post(
        f"/message-api/friends/requests/{rid}/accept", headers=auth_header(b, role="user")
    )


async def _dm_ac(client, auth_header, a, b):
    resp = await client.post(
        "/message-api/conversations", json={"other_user_id": b}, headers=auth_header(a, role="user")
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["conversation_id"]


async def _isletme_sohbeti(client, auth_header, kullanici, isletme=ISLETME):
    resp = await client.post(
        "/message-api/conversations",
        json={"business_id": isletme},
        headers=auth_header(kullanici, role="user"),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["conversation_id"]


# ---------------------------------------------------------------------------
# dm: arkadaşlık şartı
# ---------------------------------------------------------------------------
async def test_arkadas_olmayanla_sohbet_acilamaz(message_client, auth_header):
    resp = await message_client.post(
        "/message-api/conversations",
        json={"other_user_id": MERT},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 403


async def test_arkadasla_sohbet_acilir_ve_idempotenttir(message_client, auth_header):
    """İkinci 'sohbet aç' yeni satır açmaz, aynısını döner."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    birinci = await _dm_ac(message_client, auth_header, ELIF, MERT)
    # Karşı taraf da açmaya çalışsa AYNI sohbete düşmeli (çift sıralı tutuluyor).
    ikinci = await _dm_ac(message_client, auth_header, MERT, ELIF)
    assert birinci == ikinci


async def test_mesaj_gonder_ve_oku(message_client, auth_header):
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)

    gonder = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Akşam Ustanın Yeri'ne gidelim mi?"},
        headers=auth_header(ELIF, role="user"),
    )
    assert gonder.status_code == 201, gonder.text

    liste = await message_client.get(
        f"/message-api/conversations/{cid}/messages", headers=auth_header(MERT, role="user")
    )
    assert [m["body"] for m in liste.json()] == ["Akşam Ustanın Yeri'ne gidelim mi?"]


async def test_okunmamis_sayisi_ve_okundu(message_client, auth_header):
    """Okunmamış sayacı karşı tarafta artar, 'okundu' sonrası sıfırlanır."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    for metin in ("selam", "orada mısın?"):
        await message_client.post(
            f"/message-api/conversations/{cid}/messages",
            json={"body": metin},
            headers=auth_header(ELIF, role="user"),
        )

    liste = await message_client.get("/message-api/conversations", headers=auth_header(MERT, role="user"))
    assert liste.json()[0]["unread"] == 2
    assert liste.json()[0]["other_id"] == ELIF

    # Gönderenin kendi mesajları okunmamış sayılmaz.
    kendi = await message_client.get("/message-api/conversations", headers=auth_header(ELIF, role="user"))
    assert kendi.json()[0]["unread"] == 0

    okundu = await message_client.post(
        f"/message-api/conversations/{cid}/read", headers=auth_header(MERT, role="user")
    )
    assert okundu.status_code == 200

    sonra = await message_client.get("/message-api/conversations", headers=auth_header(MERT, role="user"))
    assert sonra.json()[0]["unread"] == 0

    # Gönderen, karşı tarafın okuma imlecini listede görür (çift tik sohbet açılışında
    # da doğru çizilsin); okuyan taraf için kendi imleci "karşı taraf" sayılmaz.
    elif_gozu = await message_client.get("/message-api/conversations", headers=auth_header(ELIF, role="user"))
    assert elif_gozu.json()[0]["other_last_read_at"] is not None
    assert sonra.json()[0]["other_last_read_at"] is None


async def test_arkadaslik_bozulunca_yeni_mesaj_yazilamaz(message_client, auth_header):
    """Geçmiş okunabilir kalır ama yeni mesaj 403 — 'çıkardım, hâlâ yazıyor' olmasın."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    await message_client.delete(f"/message-api/friends/{MERT}", headers=auth_header(ELIF, role="user"))

    resp = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "hâlâ buradayım"},
        headers=auth_header(MERT, role="user"),
    )
    assert resp.status_code == 403

    okuma = await message_client.get(
        f"/message-api/conversations/{cid}/messages", headers=auth_header(MERT, role="user")
    )
    assert okuma.status_code == 200


async def test_taraf_olmayan_sohbeti_goremez(message_client, auth_header):
    """403 değil 404: 'bu id'de bir sohbet var' bilgisi bile verilmez."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)

    resp = await message_client.get(
        f"/message-api/conversations/{cid}/messages", headers=auth_header(ZEYNEP, role="user")
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# İşletme sohbeti
# ---------------------------------------------------------------------------
async def test_isletme_sohbet_acamaz(message_client, auth_header):
    """Sohbeti yalnız kullanıcı başlatır (spam kapısı kapalı)."""
    resp = await message_client.post(
        "/message-api/conversations",
        json={"other_user_id": ELIF},
        headers=auth_header(ISLETME, role="business"),
    )
    assert resp.status_code == 403


async def test_isletme_gelen_sohbete_cevap_verir(message_client, auth_header):
    cid = await _isletme_sohbeti(message_client, auth_header, ELIF)
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Akşam 8'de 4 kişilik yer var mı?"},
        headers=auth_header(ELIF, role="user"),
    )

    cevap = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Var, adınıza not aldık."},
        headers=auth_header(ISLETME, role="business"),
    )
    assert cevap.status_code == 201

    panel = await message_client.get(
        "/message-api/conversations", headers=auth_header(ISLETME, role="business")
    )
    assert panel.json()[0]["other_id"] == ELIF


async def test_mesajlasma_kapaliysa_sohbet_acilmaz(message_client, auth_header, monkeypatch):
    from services.message import business_client

    async def kapali(business_id):
        return {"business_id": str(business_id), "messaging_enabled": False}

    monkeypatch.setattr(business_client, "mesajlasma_ayari", kapali)

    resp = await message_client.post(
        "/message-api/conversations",
        json={"business_id": ISLETME},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 403
    assert "kapatmış" in resp.json()["detail"]


async def test_business_servisi_dusukse_503(message_client, auth_header, monkeypatch):
    """Bağımlılık bilinçli: ayar okunamıyorsa sohbet açılmaz ama hata AÇIK söylenir."""
    from services.message import business_client

    async def patla(business_id):
        raise business_client.BusinessErisilemiyor("baglanti yok")

    monkeypatch.setattr(business_client, "mesajlasma_ayari", patla)

    resp = await message_client.post(
        "/message-api/conversations",
        json={"business_id": ISLETME},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 503


async def test_engellenen_kullanici_yazamaz(message_client, auth_header):
    """Engelleme YALNIZ işletme tarafında var; kullanıcılar arası engelleme yok."""
    cid = await _isletme_sohbeti(message_client, auth_header, ELIF)

    engel = await message_client.post(
        "/message-api/business/blocks",
        json={"user_id": ELIF, "reason": "reklam"},
        headers=auth_header(ISLETME, role="business"),
    )
    assert engel.status_code == 204

    resp = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "merhaba"},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 403

    # Engel kalkınca yeniden yazabilir.
    await message_client.delete(
        f"/message-api/business/blocks/{ELIF}", headers=auth_header(ISLETME, role="business")
    )
    tekrar = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "merhaba"},
        headers=auth_header(ELIF, role="user"),
    )
    assert tekrar.status_code == 201


async def test_kullanici_engelleme_ucu_yok(message_client, auth_header):
    """Ürün kararı: kullanıcı hesabı engelleme ucunu ÇAĞIRAMAZ (403)."""
    resp = await message_client.post(
        "/message-api/business/blocks",
        json={"user_id": MERT},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Kart paylaşımı ve şikâyet
# ---------------------------------------------------------------------------
async def test_kart_paylasiminda_ref_id_zorunlu(message_client, auth_header):
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)

    eksik = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Ustanın Yeri", "kind": "business_card"},
        headers=auth_header(ELIF, role="user"),
    )
    assert eksik.status_code == 422

    tam = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Ustanın Yeri", "kind": "business_card", "ref_id": ISLETME},
        headers=auth_header(ELIF, role="user"),
    )
    assert tam.status_code == 201
    assert tam.json()["ref_id"] == ISLETME


async def test_mesaj_sikayeti_admin_kuyruguna_duser(message_client, auth_header, internal_headers):
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    msg = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "uygunsuz içerik"},
        headers=auth_header(ELIF, role="user"),
    )
    mid = msg.json()["message_id"]

    bildir = await message_client.post(
        f"/message-api/messages/{mid}/report",
        json={"reason": "Hakaret veya nefret söylemi"},
        headers=auth_header(MERT, role="user"),
    )
    assert bildir.status_code == 204

    kuyruk = await message_client.get(
        "/message-api/internal/message-reports", headers=internal_headers
    )
    assert kuyruk.status_code == 200
    assert len(kuyruk.json()) == 1

    # 'removed' kararı metni kaldırır ama satırı silmez (denetlenebilirlik).
    rid = kuyruk.json()[0]["report_id"]
    karar = await message_client.post(
        f"/message-api/internal/message-reports/{rid}/resolve?status=removed",
        headers=internal_headers,
    )
    assert karar.status_code == 204

    liste = await message_client.get(
        f"/message-api/conversations/{cid}/messages", headers=auth_header(MERT, role="user")
    )
    assert "moderasyon" in liste.json()[0]["body"]


async def test_kendi_mesajini_bildiremez(message_client, auth_header):
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    msg = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "kendi mesajım"},
        headers=auth_header(ELIF, role="user"),
    )
    resp = await message_client.post(
        f"/message-api/messages/{msg.json()['message_id']}/report",
        json={"reason": "test sebebi"},
        headers=auth_header(ELIF, role="user"),
    )
    assert resp.status_code == 422


@pytest.mark.parametrize("gecersiz", [{"other_user_id": None, "business_id": None}])
async def test_bos_sohbet_istegi_422(message_client, auth_header, gecersiz):
    resp = await message_client.post(
        "/message-api/conversations", json=gecersiz, headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# KVKK (F5)
# ---------------------------------------------------------------------------
async def test_hesap_silinince_metin_kalir_kimlik_gider(message_client, auth_header, internal_headers):
    """Ürün kararı: mesaj metni karşı tarafta DURUR, gönderen anonimleşir.

    Arkadaşlık ve istekler ise silinir — silinen kişinin ilişkileri karşı tarafta
    asılı kalmamalı."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "bu metin kalmali"},
        headers=auth_header(ELIF, role="user"),
    )

    sil = await message_client.delete(
        f"/message-api/internal/accounts/{ELIF}", headers=internal_headers
    )
    assert sil.status_code == 204

    liste = await message_client.get(
        f"/message-api/conversations/{cid}/messages", headers=auth_header(MERT, role="user")
    )
    mesaj = liste.json()[0]
    assert mesaj["body"] == "bu metin kalmali"
    assert mesaj["sender_anonymized"] is True

    arkadaslar = await message_client.get(
        "/message-api/friends", headers=auth_header(MERT, role="user")
    )
    assert arkadaslar.json() == []


async def test_hesap_silme_idempotent(message_client, auth_header, internal_headers):
    """Aynı silme işi iki kez gelirse (at-least-once teslim) sonuç değişmez."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    for _ in range(2):
        resp = await message_client.delete(
            f"/message-api/internal/accounts/{ELIF}", headers=internal_headers
        )
        assert resp.status_code == 204


async def test_hesap_silme_ucu_tokensiz_403(message_client):
    resp = await message_client.delete(f"/message-api/internal/accounts/{ELIF}")
    assert resp.status_code == 403


async def test_admin_sikayet_kuyrugunu_gorur(message_client, auth_header):
    """Admin, internal token olmadan da kuyruğu görür (role=admin ile)."""
    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    msg = await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "bildirilecek"},
        headers=auth_header(ELIF, role="user"),
    )
    await message_client.post(
        f"/message-api/messages/{msg.json()['message_id']}/report",
        json={"reason": "Alakasız içerik"},
        headers=auth_header(MERT, role="user"),
    )

    kuyruk = await message_client.get(
        "/message-api/admin/message-reports", headers=auth_header(str(uuid4()), role="admin")
    )
    assert kuyruk.status_code == 200
    assert len(kuyruk.json()) == 1


async def test_admin_olmayan_kuyrugu_goremez(message_client, auth_header):
    resp = await message_client.get(
        "/message-api/admin/message-reports", headers=auth_header(ELIF, role="user")
    )
    assert resp.status_code == 403


async def test_yeni_mesaj_bildirimi_sohbete_goturecek_bilgiyi_tasir(
    message_client, auth_header, monkeypatch
):
    """Push olayı: başlık gönderenin adı, data'da mobilin sohbeti açacağı üçlü
    (conversation_id · kind · from_id). Alıcı bağlı değil → bildirim üretilir."""
    from shared import event_bus as eb

    yakalanan = []

    async def yakala(stream, fields, **kw):
        if fields.get("type") == eb.EVENT_PUSH_NEW_MESSAGE:
            yakalanan.append(fields)
        return "0-0"

    monkeypatch.setattr(eb, "publish", yakala)

    await _arkadas_yap(message_client, auth_header, ELIF, MERT)
    cid = await _dm_ac(message_client, auth_header, ELIF, MERT)
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "akşam kebap?"}, headers=auth_header(ELIF, role="user"),
    )
    olay = yakalanan[-1]
    assert olay["recipient_id"] == MERT
    assert olay["title"] == f"ad-{ELIF[:8]}"
    assert olay["body"] == "akşam kebap?"
    assert (olay["conversation_id"], olay["kind"], olay["from_id"]) == (cid, "dm", ELIF)

    # Kart paylaşımında gövde ham başlık değil, ne paylaşıldığını söyler.
    await message_client.post(
        f"/message-api/conversations/{cid}/messages",
        json={"body": "Ustanın Yeri", "kind": "business_card", "ref_id": ISLETME},
        headers=auth_header(ELIF, role="user"),
    )
    assert yakalanan[-1]["body"] == "İşletme kartı paylaştı: Ustanın Yeri"
