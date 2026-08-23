"""
Faz 2.5 — kademeli güven: #46 · #47 · #48.

Bu dosyanın sınadığı şey "uç 200 dönüyor mu" değil, **bitti sayılma ölçütleri**:

  #46 → 150 m içinden check-in açılıyor, 1 km'den 409 + mesafe dönüyor;
        check-in'den sonra KONUM GÖNDERMEDEN yazılan yorum doğrulanıyor
        (özelliğin varlık sebebi: yorumlar evde yazılır);
        tekrar check-in yeni satır açmıyor ve süreyi UZATMIYOR;
        süresi dolmuş / bekleme süresi dolmamış check-in doğrulamıyor
  #47 → sahte QR imzası reddediliyor; başka işletmenin QR'ı bu işletmede geçmiyor;
        geçerli QR + konum kademe 2 veriyor
  #48 → doğrulanmamış yıldız ortalamaya GİRMİYOR ama görünür kalıyor;
        recompute iki takım sayaçla da idempotent;
        oy sonradan değişse bile kademe düşmüyor (yapışkan);
        eşik altında ham ortalama "unverified" etiketiyle gösteriliyor

Ayrıca KVKK: hesap silinince kişinin check-in'leri (konum geçmişi) gidiyor.
"""

from uuid import uuid4

import pytest

from shared import qr_sign

# Ankara Kızılay — test_faz1_guven.py ile AYNI referans nokta (kasıtlı: iki dosya
# aynı işletmeyi aynı yerde kuruyor, mesafe beklentileri karşılaştırılabilir olsun).
LAT, LNG = 39.9208, 32.8541

# ~1.1 km kuzey. Yarıçap 150 m olduğu için kesin olarak dışarıda.
UZAK_LAT = LAT + 0.01


def yeni_isletme(ad: str = "Check-in Ocakbaşı", **ek) -> dict:
    govde = {
        "business_name": ad,
        "city": "06",
        "district": "Çankaya",
        "latitude": LAT,
        "longitude": LNG,
        "profile_photo": "https://ornek/foto.jpg",   # şemada ZORUNLU
    }
    govde.update(ek)
    return govde


async def isletme_olustur(client, auth_header, business_id, **ek):
    return await client.post(
        "/business-api/businesses",
        json=yeni_isletme(**ek),
        headers=auth_header(business_id, "business"),
    )


async def check_in_yap(client, auth_header, bid, uid, *, lat=LAT, lng=LNG, **ek):
    govde = {"latitude": lat, "longitude": lng}
    govde.update(ek)
    return await client.post(
        f"/business-api/businesses/{bid}/check-in",
        json=govde,
        headers=auth_header(uid, "user"),
    )


async def bekleme_bitir(uid):
    """Bekleme süresini (usable_from) geçmişe çeker — 5 dk beklemeden test etmek için.

    Gerçek hayatta kullanıcı masada oturup bekliyor; testte saati ileri sarmak yerine
    kaydı geriye çekiyoruz (test hızlı kalsın)."""
    from services.business import db
    await db.get_pool().execute(
        "UPDATE check_ins SET usable_from = now() - interval '1 second' WHERE user_id = $1",
        uid,
    )


async def ziyareti_kapat(uid):
    """Ziyaret penceresini kapatır (süresi dolmuş gibi).

    ÜÇ ALAN BİRLİKTE kaydırılır: tabloda CHECK (expires_at > created_at) ve
    CHECK (usable_from <= expires_at) var; yalnız expires_at'i geçmişe çekmek
    kısıtı ihlal eder."""
    from services.business import db
    await db.get_pool().execute(
        """UPDATE check_ins
              SET created_at  = now() - interval '48 hours',
                  usable_from = now() - interval '48 hours',
                  expires_at  = now() - interval '1 minute'
            WHERE user_id = $1""",
        uid,
    )


@pytest.fixture
def qr_sirri(monkeypatch):
    """QR imzalama sırrını testte sabitler. Sır yoksa uçlar bilerek 503 döner."""
    monkeypatch.setenv("QR_SIGNING_SECRET", "test-qr-sirri-123")
    return "test-qr-sirri-123"


# ---------------------------------------------------------------------------
# #46 — check-in mekaniği
# ---------------------------------------------------------------------------
async def test_yakindan_check_in_kabul_edilir(business_client, auth_header):
    """İşletmenin yarıçapı içinden check-in açılır ve mesafe SUNUCUDA ölçülür."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await check_in_yap(business_client, auth_header, bid, uid)
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["created"] is True
    assert d["level"] == 1, "QR gönderilmedi → kademe 1 (yalnız konum) olmalı"
    assert d["distance_m"] < 150
    assert d["seconds_left"] > 0


async def test_uzaktan_check_in_409_ve_mesafe_soyler(business_client, auth_header):
    """1 km'den check-in reddedilir. 409 çünkü bu yetki değil DURUM çakışması."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await check_in_yap(business_client, auth_header, bid, uid, lat=UZAK_LAT)
    assert resp.status_code == 409, resp.text
    # Kullanıcı ne kadar uzakta olduğunu görmeli — "hata" demek yetmez.
    assert "uzakta" in resp.json()["detail"]


async def test_tekrar_check_in_yeni_satir_acmaz_ve_sureyi_uzatmaz(business_client, auth_header):
    """İdempotentlik. Süre uzasaydı 23. saatte tekrar dokunup sonsuza dek
    doğrulanmış kalmak mümkün olurdu."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    ilk = (await check_in_yap(business_client, auth_header, bid, uid)).json()
    ikinci = (await check_in_yap(business_client, auth_header, bid, uid)).json()

    assert ikinci["created"] is False, "aktif check-in varken yeni satır açıldı"
    assert ikinci["check_in_id"] == ilk["check_in_id"]
    assert ikinci["expires_at"] == ilk["expires_at"], "pencere uzatıldı — istismara açık"


async def test_kendi_isletmene_check_in_403(business_client, auth_header):
    """İşletme kendi sayfasına check-in yapıp kendini doğrulayamaz."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/check-in",
        json={"latitude": LAT, "longitude": LNG},
        headers=auth_header(bid, "business"),
    )
    assert resp.status_code == 403


async def test_sahte_konum_bayragi_reddedilir(business_client, auth_header):
    """#49 — Android Location.isMock. Root'suz cihazda Fake GPS uygulamalarını keser."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await check_in_yap(business_client, auth_header, bid, uid, is_mock=True)
    assert resp.status_code == 409
    assert "Sahte konum" in resp.json()["detail"]


async def test_dusuk_hassasiyet_reddedilir(business_client, auth_header):
    """"2 km yanılabilirim" diyen bir konum, 150 m'lik iddiayı taşıyamaz."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await check_in_yap(business_client, auth_header, bid, uid, accuracy_m=2000)
    assert resp.status_code == 409


async def test_konumsuz_isletmeye_check_in_404(business_client, auth_header):
    """Konumu tanımlı olmayan işletmede mesafe ölçülemez → doğrulama da olamaz.

    Şema lat/lng'yi zorunlu tuttuğu için böyle bir işletme uçtan yaratılamaz; eski
    kayıtlarda (konum alanı sonradan eklendi) olabilir → durumu DB'de kuruyoruz."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await db.get_pool().execute(
        "UPDATE businesses SET location = NULL WHERE business_id = $1", bid
    )
    resp = await check_in_yap(business_client, auth_header, bid, uid)
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# #46 — ÖZELLİĞİN VARLIK SEBEBİ: evden yazılan yorum doğrulanır
# ---------------------------------------------------------------------------
async def test_check_in_sonrasi_evden_yazilan_yorum_dogrulanir(business_client, auth_header):
    """Bu testin geçmesi, özelliğin var olma sebebidir.

    Kullanıcı restoranda check-in yapar, sonra EVE gider ve konum GÖNDERMEDEN
    yorumunu yazar. Yorum yine de doğrulanmış sayılmalı — çünkü yorumların çoğu
    evde yazılır ve katı kural gerçek müşteriyi susturmuş olurdu.
    """
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await bekleme_bitir(uid)   # kullanıcı masada oturdu, bekleme süresi doldu

    # Konum YOK — kullanıcı evde.
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Et tazeydi, porsiyon iyiydi."},
        headers=auth_header(uid, "user"),
    )
    assert resp.status_code == 201, resp.text
    d = resp.json()
    assert d["verification_level"] == 1
    assert d["verified_at_location"] is True, "#23 geriye uyum alanı da dolmalı"
    assert d["check_in_id"] is not None, "hangi ziyaretin yetkilendirdiği izlenebilmeli"


async def test_check_insiz_yorum_yazilir_ama_dogrulanmaz(business_client, auth_header):
    """Kimse susturulmaz: doğrulanmamış yorum 201 döner, yalnızca kademesi 0'dır."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Uzaktan yazıyorum."},
        headers=auth_header(uid, "user"),
    )
    assert resp.status_code == 201
    assert resp.json()["verification_level"] == 0


async def test_suresi_dolmus_check_in_dogrulamaz(business_client, auth_header):
    """Pencere kapandıktan sonra yazılan yorum doğrulanmamalı."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)

    await ziyareti_kapat(uid)

    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Süre dolduktan sonra."},
        headers=auth_header(uid, "user"),
    )
    assert resp.json()["verification_level"] == 0


async def test_bekleme_suresi_dolmadan_dogrulamaz(business_client, auth_header):
    """#49 — "önünden geçerken dokunma" freni: usable_from gelmeden doğrulama yok.

    ⚠️ Bekleme süresini ORTAMA BIRAKMIYORUZ: `.env`'de geliştirme kolaylığı için
    CHECKIN_DWELL_MINUTES=0 olabilir (telefonda test ederken 5 dk beklenmesin diye).
    Test o değere bağlı kalsaydı ayar değişince sessizce anlamsızlaşırdı — burada
    durumu doğrudan kuruyoruz."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await db.get_pool().execute(
        "UPDATE check_ins SET usable_from = now() + interval '10 minutes' WHERE user_id = $1",
        uid,
    )

    resp = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Daha yeni geldim."},
        headers=auth_header(uid, "user"),
    )
    assert resp.json()["verification_level"] == 0


# ---------------------------------------------------------------------------
# #47 — QR imzası
# ---------------------------------------------------------------------------
def test_qr_imzasi_baska_isletmeye_gecmez(qr_sirri):
    """İmza business_id'ye bağlı: b= değiştirilirse doğrulama tutmaz."""
    a, b = str(uuid4()), str(uuid4())
    imza = qr_sign.sign(a)
    assert qr_sign.verify(a, imza) is True
    assert qr_sign.verify(b, imza) is False


def test_qr_sirri_yoksa_uretim_patlar(monkeypatch):
    """Fail-closed: sır yoksa boş/sahte imza üretmek yerine hata verilir."""
    monkeypatch.delenv("QR_SIGNING_SECRET", raising=False)
    with pytest.raises(ValueError):
        qr_sign.sign(str(uuid4()))
    # Doğrulama tarafı da kapalı kalır (istisna fırlatmadan False)
    assert qr_sign.verify(str(uuid4()), "a" * 64) is False


async def test_isletme_kendi_qrini_alabilir(business_client, auth_header, qr_sirri):
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await business_client.get(
        "/business-api/businesses/me/qr", headers=auth_header(bid, "business")
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["payload"].startswith("lezzetkapisi://checkin?b=")
    assert qr_sign.verify(str(bid), d["signature"]) is True


async def test_sahte_qr_ile_check_in_403(business_client, auth_header, qr_sirri):
    """Uydurma imza reddedilir — yoksa QR'ın hiçbir anlamı kalmazdı."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await check_in_yap(
        business_client, auth_header, bid, uid,
        qr_payload=f"lezzetkapisi://checkin?b={bid}&sig={'0' * 64}",
    )
    assert resp.status_code == 403


async def test_baska_isletmenin_qri_burada_gecmez(business_client, auth_header, qr_sirri):
    """Yandaki dükkânın QR'ını okutup buraya check-in yapmak engellenmeli."""
    bid, baska, uid = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await check_in_yap(
        business_client, auth_header, bid, uid,
        qr_payload=qr_sign.build_payload(str(baska)),
    )
    assert resp.status_code == 403


async def test_gecerli_qr_kademe_2_verir(business_client, auth_header, qr_sirri):
    """QR + konum = en güçlü kanıt. QR sızsa bile konum şartı onu tek başına işe yaramaz kılar."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    resp = await check_in_yap(
        business_client, auth_header, bid, uid, qr_payload=qr_sign.build_payload(str(bid))
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["level"] == 2


async def test_aktif_ziyaret_varken_de_sahte_qr_reddedilir(
    business_client, auth_header, qr_sirri
):
    """GERİLEME TESTİ — canlıda yakalanan hata: "rastgele QR kabul ediliyor".

    Sebep sıralamaydı: aktif-ziyaret kısayolu (idempotentlik) QR doğrulamasından ÖNCE
    çalışıyordu. Bir kez check-in yapmış kullanıcı sonrasında NE OKUTURSA OKUTSUN 200
    alıyordu — QR hiç değerlendirilmiyordu. Kullanıcıya "kabul edildi" gibi görünüyordu.

    Güvenlik açığı DEĞİLDİ (kademe 2'ye yükselmiyordu) ama sessizce yanlış geri
    bildirim veriyordu: geçersiz kod ile geçerli kod aynı yanıtı üretiyordu.
    """
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    # 1) Önce normal (konumlu) check-in → aktif ziyaret açılır.
    ilk = await check_in_yap(business_client, auth_header, bid, uid)
    assert ilk.status_code == 200, ilk.text
    assert ilk.json()["level"] == 1

    # 2) Aynı kullanıcı şimdi UYDURMA bir QR okutuyor. Aktif ziyareti var diye
    #    geçilmemeli — geçersiz kod her durumda 403 olmalı.
    sahte = await check_in_yap(
        business_client, auth_header, bid, uid,
        qr_payload=f"lezzetkapisi://checkin?b={bid}&sig={'0' * 64}",
    )
    assert sahte.status_code == 403, (
        "aktif ziyaret varken sahte QR sessizce kabul edildi (kısayol QR'ı atlıyor)"
    )

    # 3) QR metni hiç ayrıştırılamıyorsa (rastgele bir karekod) da aynı sonuç.
    alakasiz = await check_in_yap(
        business_client, auth_header, bid, uid,
        qr_payload="https://ornek.com/rastgele-bir-qr",
    )
    assert alakasiz.status_code == 403, "alakasız QR metni aktif ziyaret yüzünden kabul edildi"


# ---------------------------------------------------------------------------
# #48 — puanı doğrulamaya bağla
# ---------------------------------------------------------------------------
async def _recompute(client, internal_headers, bid):
    await client.post(
        f"/business-api/internal/businesses/{bid}/recompute-stats", headers=internal_headers
    )


async def test_dogrulanmamis_yildiz_ortalamaya_girmez(
    business_client, auth_header, internal_headers
):
    """Özelliğin çekirdeği: doğrulanmamış oy GÖRÜNÜR ama puanı belirlemez.

    A check-in yapıp 5 verir, B check-in'siz 1 verir.
    Ham ortalama 3.0 (iki oy), doğrulanmış ortalama 5.0 (tek oy).
    """
    bid, a, b = uuid4(), uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)

    await check_in_yap(business_client, auth_header, bid, a)
    await bekleme_bitir(a)
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 5},
        headers=auth_header(a, "user"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 1},
        headers=auth_header(b, "user"),
    )
    await _recompute(business_client, internal_headers, bid)

    d = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    assert d["count_star"] == 2
    assert d["average_star"] == 3.0, "ham ortalama tüm oyları saymaya devam etmeli"
    assert d["count_star_verified"] == 1
    assert d["average_star_verified"] == 5.0


async def test_yildiz_ucu_kademeyi_geri_doner(business_client, auth_header):
    """Mobil ikinci bir istek atmadan rozeti gösterebilmeli."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await bekleme_bitir(uid)

    resp = await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 4},
        headers=auth_header(uid, "user"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verification_level"] == 1


async def test_oy_degistirilince_kademe_kaybolmaz(
    business_client, auth_header, internal_headers
):
    """YAPIŞKAN kademe. Kullanıcı oy hakkını orada bulunarak kazandı; üç gün sonra
    5'i 2'ye çekmesi aynı ziyaretin dürüst düzeltmesidir.

    Yapışkan olmasaydı işletmenin ortalaması, kullanıcı hiçbir şey yapmadan yalnızca
    takvim ilerlediği için değişirdi.
    """
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await bekleme_bitir(uid)
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 5},
        headers=auth_header(uid, "user"),
    )

    # Ziyaret penceresi kapansın, sonra kullanıcı oyunu düzeltsin.
    await ziyareti_kapat(uid)
    resp = await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 2},
        headers=auth_header(uid, "user"),
    )
    assert resp.json()["verification_level"] == 1, "kademe düştü — dürüst düzeltme cezalandırıldı"

    await _recompute(business_client, internal_headers, bid)
    d = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    assert d["average_star_verified"] == 2.0, "düzeltilmiş oy doğrulanmış ortalamaya yansımalı"


async def test_recompute_dogrulanmisla_da_idempotent(
    business_client, auth_header, internal_headers
):
    """FILTER yalnız bir toplama koşuludur → baştan-hesap deseni bozulmamalı."""
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await bekleme_bitir(uid)
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 4},
        headers=auth_header(uid, "user"),
    )

    await _recompute(business_client, internal_headers, bid)
    ilk = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    for _ in range(3):
        await _recompute(business_client, internal_headers, bid)
    son = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()

    alanlar = ("count_star", "average_star", "count_star_verified", "average_star_verified")
    assert {k: ilk[k] for k in alanlar} == {k: son[k] for k in alanlar}


async def test_esik_altinda_ham_ortalama_gosterilir(
    business_client, auth_header, internal_headers
):
    """Eşik (varsayılan 3) altında doğrulanmış ortalama GÖSTERİLMEZ.

    Eşiksiz kural, 1 doğrulanmış 5 yıldızın 40 gerçek oyu gölgeleyip "5.0" göstermesine
    izin verirdi — doğrulamayı güven aracı olmaktan çıkarıp yeni bir manipülasyon
    aracına çevirirdi.
    """
    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)
    await bekleme_bitir(uid)
    await business_client.post(
        f"/business-api/businesses/{bid}/star", json={"star_value": 5},
        headers=auth_header(uid, "user"),
    )
    await _recompute(business_client, internal_headers, bid)

    d = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    assert d["display_star_source"] == "unverified"
    assert d["display_star"] == 5.0  # ham ortalama (tek oy var, o da 5)


async def test_esik_ustunde_dogrulanmis_gosterilir(
    business_client, auth_header, internal_headers
):
    """Üç doğrulanmış oy birikince gösterim doğrulanmışa geçer — demo anlatısı bu."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    for _ in range(3):
        uid = uuid4()
        await check_in_yap(business_client, auth_header, bid, uid)
        await bekleme_bitir(uid)
        await business_client.post(
            f"/business-api/businesses/{bid}/star", json={"star_value": 4},
            headers=auth_header(uid, "user"),
        )
    await _recompute(business_client, internal_headers, bid)

    d = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    assert d["display_star_source"] == "verified"
    assert d["display_star"] == 4.0
    assert d["display_star_count"] == 3


async def test_hicbir_oy_yoksa_kaynak_none(business_client, auth_header):
    """Sıfır oy: "0.0 yıldız" göstermek yanıltıcı olurdu → "henüz değerlendirilmedi"."""
    bid = uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    d = (await business_client.get(f"/business-api/businesses/{bid}",
                              headers=auth_header(uuid4(), "user"))).json()
    assert d["display_star_source"] == "none"
    assert d["display_star"] is None


# ---------------------------------------------------------------------------
# KVKK — check-in kişisel veridir (konum + zaman)
# ---------------------------------------------------------------------------
async def test_hesap_silinince_check_inler_gider(
    business_client, auth_header, internal_headers
):
    """Bu satır atlanırsa hesap silinmiş olmasına rağmen konum geçmişi sistemde kalır."""
    from services.business import db

    bid, uid = uuid4(), uuid4()
    await isletme_olustur(business_client, auth_header, bid)
    await check_in_yap(business_client, auth_header, bid, uid)

    await business_client.delete(
        f"/business-api/internal/businesses/{uid}", headers=internal_headers
    )
    kalan = await db.get_pool().fetchval(
        "SELECT count(*) FROM check_ins WHERE user_id = $1", uid
    )
    assert kalan == 0


# ---------------------------------------------------------------------------
# #49 — Menü tarafı: kademe business servisinden gelir, kota menu_db'de sayılır
#
# Menu ve Business AYRI ASGI uygulamaları (database-per-service); testte aralarında
# gerçek HTTP yok. Köprüyü (_active_check_in) monkeypatch ile taklit ediyoruz —
# sınadığımız şey HTTP'nin kendisi değil, gelen cevabın NASIL YORUMLANDIĞI.
# ---------------------------------------------------------------------------
MENU_BUSINESS_ID = uuid4()


def yeni_urun(ad: str = "Adana Kebap", fiyat: float = 180.0) -> dict:
    return {
        "food_name": ad,
        "food_description": "test",
        "food_price": fiyat,
        "food_photo_url": "https://ornek/yemek.jpg",
        "category_ids": [1],
    }


async def urun_ekle(client, auth_header, ad="Adana Kebap"):
    resp = await client.post(
        "/menu-api/menu", json=yeni_urun(ad),
        headers=auth_header(MENU_BUSINESS_ID, "business"),
    )
    return resp.json()["menu_id"]


@pytest.fixture
def sahte_checkin(monkeypatch):
    """Business servisinin "aktif ziyaret var" cevabını taklit eder."""
    from services.menu.routers import menu as menu_router

    def kur(check_in_id=None, level=1):
        cid = str(check_in_id or uuid4())

        async def _sahte(user_id, business_id):
            return {"active": True, "check_in_id": cid, "level": level}

        monkeypatch.setattr(menu_router, "_active_check_in", _sahte)
        return cid

    return kur


async def test_menu_yorumu_check_in_ile_dogrulanir(menu_client, auth_header, sahte_checkin):
    """Aktif ziyareti olan kullanıcının menü yorumu doğrulanmış sayılır."""
    sahte_checkin()
    mid = await urun_ekle(menu_client, auth_header)

    resp = await menu_client.post(
        f"/menu-api/menu/{mid}/comment", json={"comment": "Kebap güzeldi."},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 201, resp.text
    d = resp.json()
    assert d["verification_level"] == 1
    assert d["verified_at_location"] is True
    assert d["check_in_id"] is not None


async def test_business_erisilemezse_yorum_yazilir_ama_dogrulanmaz(
    menu_client, auth_header, monkeypatch
):
    """FAIL-OPEN yazmada, FAIL-CLOSED rozette — planın en önemli güvenlik kararı.

    Business servisi çökmüşken:
      · yorum YİNE kaydedilir (201) — bir servisin kesintisi, kullanıcının yazdığını
        kaybetmeyi haklı çıkarmaz,
      · ama DOĞRULANMAZ — fail-open olsaydı saldırı tarifi hazırdı: "internal ucu tıka,
        her şey otomatik doğrulansın". Kalkanı devre dışı bırakmanın yolu, kalkanı
        zorlamak olamaz.
    """
    import httpx as _httpx
    from services.menu.routers import menu as menu_router

    async def _cokmus(user_id, business_id):
        raise _httpx.ConnectError("business servisi kapalı")

    monkeypatch.setattr(menu_router, "_active_check_in", _cokmus)
    mid = await urun_ekle(menu_client, auth_header)

    resp = await menu_client.post(
        f"/menu-api/menu/{mid}/comment", json={"comment": "Servis kapalıyken yazdım."},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 201, "fail-open bozuldu: kullanıcının yorumu kaybedildi"
    assert resp.json()["verification_level"] == 0, \
        "fail-closed bozuldu: servis çökünce her şey doğrulanır hale geldi"


async def test_menu_yildizi_kademe_doner(menu_client, auth_header, sahte_checkin):
    sahte_checkin()
    mid = await urun_ekle(menu_client, auth_header)
    resp = await menu_client.post(
        f"/menu-api/menu/{mid}/star", json={"star_value": 5},
        headers=auth_header(uuid4(), "user"),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verification_level"] == 1


async def test_check_in_kotasi_asilinca_dogrulanmaz(
    menu_client, auth_header, sahte_checkin
):
    """#49 — bir ziyaretle en fazla 5 FARKLI yemek doğrulanır; 6.'sı kaydedilir ama doğrulanmaz.

    Bir masada 5 çeşitten fazla yenmez. Kotasız olsaydı tek check-in'le 40 yemeğe
    puan verilebilirdi — jüri bunu ilk soracak yerlerden biri."""
    sahte_checkin()                      # hepsi AYNI check_in_id'yi kullanır
    uid = uuid4()

    for i in range(5):
        mid = await urun_ekle(menu_client, auth_header, ad=f"Yemek {i}")
        r = await menu_client.post(
            f"/menu-api/menu/{mid}/star", json={"star_value": 5},
            headers=auth_header(uid, "user"),
        )
        assert r.json()["verification_level"] == 1, f"{i}. yemek doğrulanmadı"

    altinci = await urun_ekle(menu_client, auth_header, ad="Altıncı")
    r = await menu_client.post(
        f"/menu-api/menu/{altinci}/star", json={"star_value": 5},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 200, "kota dolunca oy REDDEDİLMEMELİ, yalnız doğrulanmamalı"
    assert r.json()["verification_level"] == 0


async def test_ayni_yemegin_puani_degisince_kota_tekrar_tuketilmez(
    menu_client, auth_header, sahte_checkin
):
    """Kota DISTINCT menu_id üzerinden sayılır: kullanıcı fikrini değiştirip aynı
    yemeğe tekrar puan verirse kotadan ikinci kez düşmemeli."""
    sahte_checkin()
    uid = uuid4()
    mid = await urun_ekle(menu_client, auth_header)

    for deger in (5, 4, 3):
        r = await menu_client.post(
            f"/menu-api/menu/{mid}/star", json={"star_value": deger},
            headers=auth_header(uid, "user"),
        )
        assert r.json()["verification_level"] == 1

    # Kota hâlâ 4 boş slot bırakmış olmalı → yeni bir yemek doğrulanabilir
    baska = await urun_ekle(menu_client, auth_header, ad="Başka Yemek")
    r = await menu_client.post(
        f"/menu-api/menu/{baska}/star", json={"star_value": 5},
        headers=auth_header(uid, "user"),
    )
    assert r.json()["verification_level"] == 1, "kota gereksiz yere tüketildi"


async def test_menu_recompute_dogrulanmis_ortalama(
    menu_client, auth_header, internal_headers, sahte_checkin, monkeypatch
):
    """Doğrulanmamış menü oyu ortalamaya girmez — business tarafıyla aynı kural."""
    from services.menu.routers import menu as menu_router

    mid = await urun_ekle(menu_client, auth_header)

    # A: aktif ziyareti var → 5
    sahte_checkin()
    await menu_client.post(
        f"/menu-api/menu/{mid}/star", json={"star_value": 5},
        headers=auth_header(uuid4(), "user"),
    )

    # B: ziyareti yok → 1
    async def _yok(user_id, business_id):
        return None

    monkeypatch.setattr(menu_router, "_active_check_in", _yok)
    await menu_client.post(
        f"/menu-api/menu/{mid}/star", json={"star_value": 1},
        headers=auth_header(uuid4(), "user"),
    )

    await menu_client.post(
        f"/menu-api/internal/menu/{mid}/recompute-stats", headers=internal_headers,
    )
    d = (await menu_client.get(f"/menu-api/menu/{mid}",
                               headers=auth_header(uuid4(), "user"))).json()
    assert d["count_star"] == 2
    assert d["average_star"] == 3.0
    assert d["count_star_verified"] == 1
    assert d["average_star_verified"] == 5.0
