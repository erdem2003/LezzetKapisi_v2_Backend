"""
Ödüllü reklam (AdMob rewarded) — shared/odul.py + /user-api/odul/* + yorum-analizi kilidi.

Sınanan şeyler "uç 200 dönüyor mu" değil, ödül defterinin SÖZLERİ:
  - canlıda istemci kendine ödül yazamaz (talep kapalıyken 403)
  - aynı reklam gösterimi iki kez ödül vermez (idempotentlik: reklam_islem_id / transaction_id)
  - günlük tavan varsayılan olarak YOK (sınırsız); sayı yazılırsa tavan yine 429 verir
  - SSV imzası doğrulanmadan hiçbir şey verilmez (400), imza HAM sorgu üzerinden
  - rate_limit sınırı aşınca bonusu ATOMİK harcar; bonus yoksa 429'a X-Odul-Mumkun ekler
  - yorum analizi kilitliyken 403 + X-Odul-Gerekli, ödülden sonra 200

Hak defteri Cache Redis'te; testler gerçek Redis'in 1 numaralı DB'sini kullanır
(test_faz1_guven.py'deki `cache_acik` deseni). Redis yoksa atlanır.
"""

import base64
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Depends, FastAPI

from shared import cache, odul
from shared.ratelimit import rate_limit


@pytest.fixture
async def cache_acik():
    """Ödül defteri Cache Redis'te; testte app lifespan çalışmadığı için elle açılır."""
    url = "redis://localhost:6379/1"
    client = await cache.init_cache(url)
    try:
        await client.ping()
    except Exception:
        await cache.close_cache()
        pytest.skip("Cache Redis erişilemiyor; ödül defteri sınanamıyor.")
    await client.flushdb()          # yalnızca test veritabanı (DB 1)
    yield client
    await client.flushdb()
    await cache.close_cache()


@pytest.fixture
def talep_acik(monkeypatch):
    from services.user.config import settings

    monkeypatch.setattr(settings, "odul_istemci_talebi", True)


def _talep(tur: str, islem: str | None = None, hedef=None) -> dict:
    govde = {"tur": tur, "reklam_islem_id": islem or f"islem-{uuid4()}"}
    if hedef is not None:
        govde["hedef_id"] = str(hedef)
    return govde


# ---------------------------------------------------------------------------
# /odul/durum
# ---------------------------------------------------------------------------
async def test_durum_tokensiz_401(user_client):
    assert (await user_client.get("/user-api/odul/durum")).status_code == 401


async def test_durum_bos_hesapta_tam_haklar(user_client, auth_header, cache_acik):
    resp = await user_client.get("/user-api/odul/durum", headers=auth_header(uuid4()))
    assert resp.status_code == 200
    assert resp.json() == {
        # gunluk_kalan None = sınırsız (kullanıcı kararı: istediği kadar reklam izleyebilsin)
        "chatbot": {"bonus": 0, "gunluk_kalan": None},
        "tts": {"bonus": 0, "gunluk_kalan": None},
        "yorum_analizi": {"gunluk_kalan": None},
        "gunluk_kasa": {"acilabilir": True},
        "foto_ara": {"bonus": 0, "gunluk_kalan": None},
        "karar": {"bonus": 0, "gunluk_kalan": None},
        "menu_analizi": {"gunluk_kalan": None},
        "bugun_toplam": 0,
        "istemci_talebi": False,                 # varsayılan KAPALI (canlı güvenliği)
    }


async def test_redis_yoksa_durum_503(user_client, auth_header):
    """Hak okunamıyorsa uydurma bir durum dönmez: 503. (cache_acik YOK → istemci kurulmamış.)"""
    resp = await user_client.get("/user-api/odul/durum", headers=auth_header(uuid4()))
    assert resp.status_code == 503


# ---------------------------------------------------------------------------
# /odul/talep
# ---------------------------------------------------------------------------
async def test_talep_kapaliyken_403(user_client, auth_header, cache_acik):
    """Canlıda istemci kendine ödül yazamaz — yalnız imzalı SSV verir."""
    resp = await user_client.post("/user-api/odul/talep", json=_talep("chatbot"),
                                  headers=auth_header(uuid4()))
    assert resp.status_code == 403


async def test_talep_bonus_verir_ve_durum_artar(user_client, auth_header, cache_acik, talep_acik):
    sub = uuid4()
    resp = await user_client.post("/user-api/odul/talep", json=_talep("chatbot"),
                                  headers=auth_header(sub))
    assert resp.status_code == 200
    veri = resp.json()
    assert veri["tur"] == "chatbot" and veri["verildi"] is True
    assert veri["durum"]["chatbot"] == {"bonus": 10, "gunluk_kalan": None}
    assert veri["durum"]["tts"]["bonus"] == 0
    assert veri["durum"]["istemci_talebi"] is True

    durum = (await user_client.get("/user-api/odul/durum", headers=auth_header(sub))).json()
    assert durum["chatbot"]["bonus"] == 10


async def test_ayni_islem_id_ikinci_kez_verilmez(user_client, auth_header, cache_acik, talep_acik):
    """Ağ kopunca mobil tekrar dener: ikinci deneme 200 ama ödül İKİ KEZ yazılmaz."""
    sub, govde = uuid4(), _talep("tts", islem="ayni-reklam-123")
    ilk = await user_client.post("/user-api/odul/talep", json=govde, headers=auth_header(sub))
    ikinci = await user_client.post("/user-api/odul/talep", json=govde, headers=auth_header(sub))
    assert ilk.json()["verildi"] is True
    assert ikinci.status_code == 200 and ikinci.json()["verildi"] is False
    assert ikinci.json()["durum"]["tts"] == {"bonus": 10, "gunluk_kalan": None}


async def test_gunluk_sinir_yok_istedigi_kadar_izler(user_client, auth_header, cache_acik, talep_acik):
    """Günlük tavan kaldırıldı: 8 reklam = 8 ödül (+80 soru). Her gösterim ayrı işlem kimliği."""
    sub = uuid4()
    for _ in range(8):
        r = await user_client.post("/user-api/odul/talep", json=_talep("chatbot"),
                                   headers=auth_header(sub))
        assert r.status_code == 200 and r.json()["verildi"] is True

    durum = (await user_client.get("/user-api/odul/durum", headers=auth_header(sub))).json()
    assert durum["chatbot"] == {"bonus": 80, "gunluk_kalan": None}


async def test_kasa_tekrar_tekrar_acilir(user_client, auth_header, cache_acik, talep_acik):
    """Kasa artık günde bir değil: her açılış +5 soru, +5 sesli yanıt; hep açılabilir kalır."""
    sub = uuid4()
    for _ in range(2):
        r = await user_client.post("/user-api/odul/talep", json=_talep("gunluk_kasa"),
                                   headers=auth_header(sub))
        assert r.status_code == 200 and r.json()["verildi"] is True
    durum = r.json()["durum"]
    assert durum["chatbot"]["bonus"] == 10 and durum["tts"]["bonus"] == 10
    assert durum["gunluk_kasa"]["acilabilir"] is True


async def test_sinir_geri_konursa_429(user_client, auth_header, cache_acik, talep_acik, monkeypatch):
    """Tavan mekanizması duruyor: GUNLUK_SINIR'e sayı yazılırsa yine 429 verir."""
    from shared import odul
    monkeypatch.setitem(odul.GUNLUK_SINIR, "chatbot", 1)
    sub = uuid4()
    ilk = await user_client.post("/user-api/odul/talep", json=_talep("chatbot"), headers=auth_header(sub))
    ikinci = await user_client.post("/user-api/odul/talep", json=_talep("chatbot"), headers=auth_header(sub))
    assert ilk.status_code == 200 and ikinci.status_code == 429
    assert ikinci.json()["detail"] == "Bugünkü ödül hakkın doldu."


async def test_yorum_analizi_hedefsiz_422(user_client, auth_header, cache_acik, talep_acik):
    resp = await user_client.post("/user-api/odul/talep", json=_talep("yorum_analizi"),
                                  headers=auth_header(uuid4()))
    assert resp.status_code == 422


async def test_talep_dakikada_10_siniri(user_client, auth_header, cache_acik, talep_acik):
    """Talep ucunun kendi hız sınırı: 11. istek 429 (tekrarlanan islem_id ödül vermese bile sayılır)."""
    sub, govde = uuid4(), _talep("chatbot", islem="tekrar-tekrar-1")
    kodlar = [
        (await user_client.post("/user-api/odul/talep", json=govde, headers=auth_header(sub))).status_code
        for _ in range(11)
    ]
    assert kodlar[:10] == [200] * 10 and kodlar[10] == 429


# ---------------------------------------------------------------------------
# /odul/ssv — Google AdMob Server-Side Verification
# ---------------------------------------------------------------------------
KEY_ID = "3335741209"


@pytest.fixture
def ssv_anahtari(monkeypatch):
    """Google'ın anahtar sunucusu yerine kendi ürettiğimiz P-256 çifti (ağa çıkılmaz)."""
    ozel = ec.generate_private_key(ec.SECP256R1())
    pem = ozel.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()

    async def _sahte_cek():
        return {KEY_ID: pem}

    monkeypatch.setattr(odul, "_anahtarlari_cek", _sahte_cek)
    monkeypatch.setattr(odul, "_anahtarlar", {})
    monkeypatch.setattr(odul, "_anahtar_zamani", 0.0)
    return ozel


def _ssv_sorgu(ozel, *, user_id, custom_data, transaction_id, key_id=KEY_ID, bozan=None) -> str:
    """Google'ın biçiminde imzalı sorgu dizgisi: signature ve key_id EN SONDA,
    imzalanan içerik ondan önceki HAM (percent-encoded) kısım."""
    icerik = urlencode({
        "ad_network": "5450213213286189855",
        "ad_unit": "1234567890",
        "custom_data": custom_data,          # ":" → %3A — ham/decode ayrımını sınar
        "reward_amount": "1",
        "reward_item": "Reward",
        "timestamp": "1759248000000",
        "transaction_id": transaction_id,
        "user_id": str(user_id),
    })
    imza = ozel.sign(icerik.encode(), ec.ECDSA(hashes.SHA256()))
    imza_b64 = base64.urlsafe_b64encode(imza).rstrip(b"=").decode()
    if bozan:
        icerik = bozan(icerik)
    return f"{icerik}&signature={imza_b64}&key_id={key_id}"


async def test_ssv_gecerli_imza_hak_verir_ve_idempotent(user_client, auth_header, cache_acik, ssv_anahtari):
    """SSV kimliksizdir: tek güvence imza. Google aynı callback'i yeniden denerse ödül tekrar yazılmaz."""
    sub = uuid4()
    sorgu = _ssv_sorgu(ssv_anahtari, user_id=sub, custom_data="chatbot",
                       transaction_id="a1b2c3d4e5f60718")
    ilk = await user_client.get(f"/user-api/odul/ssv?{sorgu}")
    assert ilk.status_code == 200 and ilk.json() == {"verildi": True}
    ikinci = await user_client.get(f"/user-api/odul/ssv?{sorgu}")
    assert ikinci.status_code == 200 and ikinci.json() == {"verildi": False}

    durum = (await user_client.get("/user-api/odul/durum", headers=auth_header(sub))).json()
    assert durum["chatbot"] == {"bonus": 10, "gunluk_kalan": None}


async def test_ssv_oynanmis_sorgu_400(user_client, auth_header, cache_acik, ssv_anahtari):
    """İmzadan sonra user_id başkasıyla değiştirilirse (ödülü kendine çekme) 400; hiçbir şey verilmez."""
    kurban, saldirgan = uuid4(), uuid4()
    sorgu = _ssv_sorgu(ssv_anahtari, user_id=kurban, custom_data="tts",
                       transaction_id="oynanmis-00001",
                       bozan=lambda s: s.replace(str(kurban), str(saldirgan)))
    resp = await user_client.get(f"/user-api/odul/ssv?{sorgu}")
    assert resp.status_code == 400
    durum = (await user_client.get("/user-api/odul/durum", headers=auth_header(saldirgan))).json()
    assert durum["tts"]["bonus"] == 0


async def test_ssv_bilinmeyen_anahtar_ve_imzasiz_400(user_client, cache_acik, ssv_anahtari):
    sorgu = _ssv_sorgu(ssv_anahtari, user_id=uuid4(), custom_data="chatbot",
                       transaction_id="bilinmeyen-key", key_id="999")
    assert (await user_client.get(f"/user-api/odul/ssv?{sorgu}")).status_code == 400
    assert (await user_client.get("/user-api/odul/ssv?user_id=x&custom_data=chatbot")).status_code == 400


async def test_ssv_yorum_analizi_custom_data(user_client, cache_acik, ssv_anahtari):
    sub, bid = uuid4(), uuid4()
    sorgu = _ssv_sorgu(ssv_anahtari, user_id=sub, custom_data=f"yorum_analizi:{bid}",
                       transaction_id="analiz-islem-01")
    resp = await user_client.get(f"/user-api/odul/ssv?{sorgu}")
    assert resp.status_code == 200 and resp.json() == {"verildi": True}
    assert await odul.analiz_bitisi(str(sub), str(bid)) is not None


async def test_ssv_imzali_ama_bozuk_custom_data_200(user_client, cache_acik, ssv_anahtari):
    """İmza geçerli ama ödül tanımsız → 200 verildi=false (Google'ın tekrar denemesi sonucu değiştirmez)."""
    sorgu = _ssv_sorgu(ssv_anahtari, user_id=uuid4(), custom_data="bedava_para",
                       transaction_id="bozuk-custom-1")
    resp = await user_client.get(f"/user-api/odul/ssv?{sorgu}")
    assert resp.status_code == 200 and resp.json() == {"verildi": False}


# ---------------------------------------------------------------------------
# rate_limit ↔ bonus entegrasyonu
# ---------------------------------------------------------------------------
def _mini_app() -> FastAPI:
    """Chatbot'u (LLM, graph) ayağa kaldırmadan aynı scope adıyla sınırı sınamak için."""
    app = FastAPI()

    @app.get("/sohbet", dependencies=[Depends(rate_limit("chatbot", limit=2, window_s=60))])
    async def sohbet():
        return {"ok": True}

    @app.get("/yorum", dependencies=[Depends(rate_limit("comment", limit=1, window_s=60))])
    async def yorum():
        return {"ok": True}

    return app


async def test_sinir_asilinca_bonus_harcanir_yoksa_429_odul_mumkun(auth_header, cache_acik):
    sub = uuid4()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_mini_app()),
                                 base_url="http://test") as c:
        h = auth_header(sub)
        assert [(await c.get("/sohbet", headers=h)).status_code for _ in range(2)] == [200, 200]

        # Taban kota bitti, bonus yok → 429 + reklam kartı ipucu; detail DEĞİŞMEDİ.
        red = await c.get("/sohbet", headers=h)
        assert red.status_code == 429
        assert red.headers.get("X-Odul-Mumkun") == "1"
        assert red.json()["detail"] == "Çok fazla istek gönderdin, lütfen biraz bekle."

        # Reklam izlendi → +10; sınır hâlâ aşılı ama istek bonustan geçer.
        assert await odul.hak_ver(str(sub), "chatbot", None, "rl-bonus-islem-1") is True
        gecti = await c.get("/sohbet", headers=h)
        assert gecti.status_code == 200
        assert gecti.headers.get("X-Odul-Bonus") == "9"

        durum = await odul.durum(str(sub))
        assert durum["chatbot"]["bonus"] == 9

        # Ödül desteklemeyen scope: 429'da X-Odul-Mumkun YOK (mobil boşuna reklam önermesin).
        await c.get("/yorum", headers=h)
        yorum_red = await c.get("/yorum", headers=h)
        assert yorum_red.status_code == 429
        assert "X-Odul-Mumkun" not in yorum_red.headers


async def test_bonus_eszamanli_harcamada_eksiye_dusmez(cache_acik):
    """Son kredi için yarışan istekler: tam bakiye kadarı geçer, bakiye asla negatif olmaz."""
    import asyncio

    sub = str(uuid4())
    await cache_acik.set(odul.bonus_key("tts", sub), 3)
    sonuclar = await asyncio.gather(*(odul.bonus_tuket("tts", sub) for _ in range(8)))
    assert sorted(s for s in sonuclar if s is not None) == [0, 1, 2]
    assert sonuclar.count(None) == 5
    assert int(await cache_acik.get(odul.bonus_key("tts", sub))) == 0


# ---------------------------------------------------------------------------
# business — GET /businesses/{id}/yorum-analizi
# ---------------------------------------------------------------------------
async def _isletme(business_client, auth_header):
    bid = uuid4()
    r = await business_client.post(
        "/business-api/businesses",
        json={"business_name": "Analiz Lokantası", "city": "06", "district": "Çankaya",
              "latitude": 39.92, "longitude": 32.85, "profile_photo": "https://ornek/foto.jpg"},
        headers=auth_header(bid, "business"),
    )
    assert r.status_code == 201
    return bid


async def test_yorum_analizi_kilitliyken_403_odulden_sonra_200(
    business_client, user_client, auth_header, cache_acik, talep_acik
):
    bid, musteri = await _isletme(business_client, auth_header), uuid4()
    yol = f"/business-api/businesses/{bid}/yorum-analizi"

    kilitli = await business_client.get(yol, headers=auth_header(musteri))
    assert kilitli.status_code == 403
    assert kilitli.json()["detail"] == "Bu analizi görmek için kısa bir reklam izle."
    assert kilitli.headers.get("X-Odul-Gerekli") == "yorum_analizi"

    # Ödül user servisinden yazılır, business aynı Redis anahtarını okur.
    r = await user_client.post("/user-api/odul/talep",
                               json=_talep("yorum_analizi", hedef=bid), headers=auth_header(musteri))
    assert r.status_code == 200 and r.json()["durum"]["yorum_analizi"]["gunluk_kalan"] is None

    acik = await business_client.get(yol, headers=auth_header(musteri))
    assert acik.status_code == 200
    veri = acik.json()
    assert veri["business_id"] == str(bid)
    assert veri["labels"] == [0] * 8 and veri["hafta"] == 8
    assert isinstance(veri["label_trend"], list)
    assert veri["acik_bitis"].endswith("+03:00")

    # Kilit kişiye ve işletmeye özel: başka müşteri hâlâ 403.
    baskasi = await business_client.get(yol, headers=auth_header(uuid4()))
    assert baskasi.status_code == 403


async def test_yorum_analizi_olmayan_isletme_404(business_client, auth_header, cache_acik):
    resp = await business_client.get(f"/business-api/businesses/{uuid4()}/yorum-analizi",
                                     headers=auth_header(uuid4()))
    assert resp.status_code == 404


async def test_yorum_analizi_tokensiz_401(business_client):
    resp = await business_client.get(f"/business-api/businesses/{uuid4()}/yorum-analizi")
    assert resp.status_code == 401
