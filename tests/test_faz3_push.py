"""
Faz 3 — #13 push bildirimi.

Sınanan bitti sayılma ölçütleri:
  · cihaz jetonu kaydediliyor, tekrar kaydında YENİ SATIR açılmıyor
  · aynı jeton başka hesaba geçince SAHİP DEĞİŞİYOR (gizlilik: eski sahibe bildirim gitmez)
  · başkasının jetonu silinemiyor
  · internal uç token'sız 403
  · yeni yorum yazılınca stream:push'a iş düşüyor (ALICI doğru)
  · Push Worker'ın handler'ı: bilinmeyen tür / alıcısız / cihazsız işlerde
    exception FIRLATMIYOR (kalıcı durum → ACK, sonsuz retry olmasın)
"""

from uuid import uuid4

import pytest


# ---------------------------------------------------------------------------
# Cihaz jetonu uçları
# ---------------------------------------------------------------------------
async def test_cihaz_jetonu_kaydediliyor(auth_client, auth_header, kayitli_hesap):
    uid = kayitli_hesap
    r = await auth_client.post(
        "/auth/device-token",
        json={"token": "fcm-jeton-" + "a" * 20, "platform": "android"},
        headers=auth_header(uid, "user"),
    )
    assert r.status_code == 204, r.text


async def test_ayni_jeton_tekrar_kaydinda_yeni_satir_acilmaz(
    auth_client, auth_header, kayitli_hesap
):
    """Mobil bunu HER AÇILIŞTA çağırıyor; her açılış yeni satır açsaydı tablo şişerdi."""
    from services.auth import db

    uid = kayitli_hesap
    jeton = "fcm-tekrar-" + "b" * 20
    for _ in range(3):
        await auth_client.post(
            "/auth/device-token", json={"token": jeton},
            headers=auth_header(uid, "user"),
        )
    adet = await db.get_pool().fetchval(
        "SELECT count(*) FROM device_tokens WHERE token = $1", jeton,
    )
    assert adet == 1


async def test_jeton_baska_hesaba_gecince_sahip_degisir(
    auth_client, auth_header, kayitli_hesap, ikinci_hesap
):
    """GİZLİLİK TESTİ: telefonunu devreden kullanıcının bildirimleri yeni sahibe gitmemeli.

    Sahip güncellenmeseydi eski sahip hâlâ o cihaza bildirim gönderiyor olurdu.
    """
    from services.auth import db

    a, b = kayitli_hesap, ikinci_hesap
    jeton = "fcm-devir-" + "c" * 20

    await auth_client.post("/auth/device-token", json={"token": jeton},
                           headers=auth_header(a, "user"))
    await auth_client.post("/auth/device-token", json={"token": jeton},
                           headers=auth_header(b, "user"))

    sahip = await db.get_pool().fetchval(
        "SELECT subject_id FROM device_tokens WHERE token = $1", jeton,
    )
    assert str(sahip) == str(b), "jeton eski sahibinde kaldı — eski sahip yeni cihaza bildirim gönderebilir"

    adet = await db.get_pool().fetchval("SELECT count(*) FROM device_tokens WHERE token = $1", jeton)
    assert adet == 1, "iki satır oluştu — bildirim İKİ hesaba birden giderdi"


async def test_baskasinin_jetonu_silinemez(
    auth_client, auth_header, kayitli_hesap, ikinci_hesap
):
    """Silme koşulunda subject_id olmasaydı, biri başkasını bildirimsiz bırakabilirdi."""
    from services.auth import db

    a, b = kayitli_hesap, ikinci_hesap
    jeton = "fcm-baskasi-" + "d" * 20
    await auth_client.post("/auth/device-token", json={"token": jeton},
                           headers=auth_header(a, "user"))

    await auth_client.request(
        "DELETE", "/auth/device-token", json={"token": jeton},
        headers=auth_header(b, "user"),       # B, A'nın jetonunu silmeye çalışıyor
    )
    kalan = await db.get_pool().fetchval(
        "SELECT count(*) FROM device_tokens WHERE token = $1", jeton,
    )
    assert kalan == 1, "başkasının jetonu silindi"


async def test_kendi_jetonunu_silebilir(auth_client, auth_header, kayitli_hesap):
    from services.auth import db

    uid = kayitli_hesap
    jeton = "fcm-kendi-" + "e" * 20
    await auth_client.post("/auth/device-token", json={"token": jeton},
                           headers=auth_header(uid, "user"))
    await auth_client.request("DELETE", "/auth/device-token", json={"token": jeton},
                              headers=auth_header(uid, "user"))
    kalan = await db.get_pool().fetchval(
        "SELECT count(*) FROM device_tokens WHERE token = $1", jeton,
    )
    assert kalan == 0


async def test_internal_uc_tokensiz_403(auth_client):
    """Gateway zaten dışarıya kapatıyor; bu İKİNCİ katman (cluster içi çağrı için)."""
    r = await auth_client.get(f"/auth/internal/device-tokens/{uuid4()}")
    assert r.status_code == 403


async def test_internal_uc_jetonlari_doner(
    auth_client, auth_header, internal_headers, kayitli_hesap
):
    uid = kayitli_hesap
    for i in range(2):
        await auth_client.post(
            "/auth/device-token", json={"token": f"fcm-liste-{i}-" + "f" * 20},
            headers=auth_header(uid, "user"),
        )
    r = await auth_client.get(f"/auth/internal/device-tokens/{uid}", headers=internal_headers)
    assert r.status_code == 200
    assert len(r.json()["tokens"]) == 2


async def test_hesap_silinince_jetonlar_gider(auth_client, auth_header, kayitli_hesap):
    """CASCADE: hesap silinince cihaz kaydı da gitmeli (KVKK + ölü satır bırakmama)."""
    from services.auth import db

    uid = kayitli_hesap
    await auth_client.post("/auth/device-token", json={"token": "fcm-kvkk-" + "g" * 20},
                           headers=auth_header(uid, "user"))
    await db.get_pool().execute("DELETE FROM credentials WHERE id = $1", uid)
    kalan = await db.get_pool().fetchval(
        "SELECT count(*) FROM device_tokens WHERE subject_id = $1", uid,
    )
    assert kalan == 0


# ---------------------------------------------------------------------------
# Event yayını
# ---------------------------------------------------------------------------
async def test_yeni_yorum_push_eventi_yayinlar(business_client, auth_header, monkeypatch):
    """Yorum yazılınca stream:push'a doğru ALICIYLA iş düşmeli."""
    from shared import event_bus

    yayinlar = []

    async def sahte_publish(stream, alanlar):
        yayinlar.append((stream, alanlar))

    monkeypatch.setattr(event_bus, "publish", sahte_publish)

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses",
        json={"business_name": "Push Testi", "city": "06", "latitude": 39.9,
              "longitude": 32.8, "profile_photo": "https://o/f.jpg"},
        headers=auth_header(bid, "business"),
    )
    await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Bildirim tetiklensin."},
        headers=auth_header(uuid4(), "user"),
    )

    push = [a for s, a in yayinlar if s == event_bus.STREAM_PUSH]
    assert len(push) == 1, "stream:push'a iş düşmedi"
    assert push[0]["type"] == event_bus.EVENT_PUSH_NEW_COMMENT
    assert push[0]["recipient_id"] == str(bid), "bildirim yanlış hesaba gidiyor"


async def test_push_yayini_basarisiz_olsa_yorum_yazilir(
    business_client, auth_header, monkeypatch
):
    """Bildirim best-effort: kuyruk erişilemezse yorum YİNE kaydedilmeli.

    Tersi olsaydı bir FCM/Redis kesintisi kullanıcıların yorum yazmasını engellerdi."""
    from shared import event_bus

    async def patlayan(stream, alanlar):
        raise RuntimeError("kuyruk yok")

    monkeypatch.setattr(event_bus, "publish", patlayan)

    bid = uuid4()
    await business_client.post(
        "/business-api/businesses",
        json={"business_name": "Push Testi 2", "city": "06", "latitude": 39.9,
              "longitude": 32.8, "profile_photo": "https://o/f.jpg"},
        headers=auth_header(bid, "business"),
    )
    r = await business_client.post(
        f"/business-api/businesses/{bid}/comment",
        json={"comment": "Kuyruk kapalıyken."},
        headers=auth_header(uuid4(), "user"),
    )
    assert r.status_code == 201


# ---------------------------------------------------------------------------
# Push Worker handler sözleşmesi
# ---------------------------------------------------------------------------
def test_bilinmeyen_tur_exception_firlatmaz():
    """KALICI durum → sessizce dön (ACK). Exception atsaydı iş sonsuza dek retry
    edilip 5. denemede DLQ'ya düşerdi — oysa tekrar denemek hiçbir şeyi düzeltmez."""
    from workers.push_worker import worker

    worker.handle({"type": "push.olmayan_tur", "recipient_id": str(uuid4())})


def test_alicisiz_is_exception_firlatmaz():
    from workers.push_worker import worker

    worker.handle({"type": "push.new_comment"})


def test_cihazsiz_alici_exception_firlatmaz(monkeypatch):
    """Kullanıcı hiç giriş yapmamış ya da bildirimleri kapatmış — hata değil."""
    from workers.push_worker import auth_client, worker

    monkeypatch.setattr(auth_client, "tokens_for", lambda s: [])
    worker.handle({"type": "push.new_comment", "recipient_id": str(uuid4())})


def test_silinmis_hesap_exception_firlatmaz(monkeypatch):
    from workers.push_worker import auth_client, worker

    def yok(subject_id):
        raise auth_client.SubjectNotFound(subject_id)

    monkeypatch.setattr(auth_client, "tokens_for", yok)
    worker.handle({"type": "push.new_comment", "recipient_id": str(uuid4())})


def test_kuru_modda_gonderim_patlamaz(monkeypatch):
    """Kimlik bilgisi olmadan da akış uçtan uca çalışmalı (kuru mod)."""
    from workers.push_worker import sender

    monkeypatch.setattr(sender.settings, "fcm_credentials_file", None)
    assert sender.kuru_mod() is True
    olu = sender.gonder(["jeton-1", "jeton-2"], "Başlık", "Metin", {"x": 1})
    assert olu == []


def test_gecici_fcm_hatasi_exception_firlatir(monkeypatch):
    """GEÇİCİ hata → exception → retry. Yutulsaydı bildirim sessizce kaybolurdu."""
    from workers.push_worker import sender

    monkeypatch.setattr(sender.settings, "fcm_credentials_file", "/sahte/yol.json")
    monkeypatch.setattr(sender.settings, "fcm_project_id", "proje")
    monkeypatch.setattr(sender, "_erisim_jetonu", lambda: "sahte-jeton")

    class SahteYanit:
        status_code = 503
        text = "servis yok"

        def json(self):
            return {"error": {"status": "UNAVAILABLE"}}

    monkeypatch.setattr(sender.requests, "post", lambda *a, **k: SahteYanit())
    with pytest.raises(RuntimeError):
        sender.gonder(["jeton"], "B", "M")


def test_olu_jeton_exception_firlatmaz_ve_listelenir(monkeypatch):
    """Ölü jeton BAŞARILI sayılır ve silinmek üzere döner — sonsuza dek denenmesin."""
    from workers.push_worker import sender

    monkeypatch.setattr(sender.settings, "fcm_credentials_file", "/sahte/yol.json")
    monkeypatch.setattr(sender.settings, "fcm_project_id", "proje")
    monkeypatch.setattr(sender, "_erisim_jetonu", lambda: "sahte-jeton")

    class SahteYanit:
        status_code = 404
        text = "yok"

        def json(self):
            return {"error": {"status": "UNREGISTERED"}}

    monkeypatch.setattr(sender.requests, "post", lambda *a, **k: SahteYanit())
    olu = sender.gonder(["olu-jeton"], "B", "M")
    assert olu == ["olu-jeton"]


def test_mesaj_bildirimi_mesajlar_kanalina_duser():
    """Faz 8 — arka planda sistem bildirimi çizer; kanal sunucudan gelir."""
    from workers.push_worker import sender

    assert sender.android_kanali({"type": "push.new_message"}) == "mesajlar"
    assert sender.android_kanali({"type": "push.friend_request"}) == "mesajlar"
    # Türe göre ayrı kanallar: kullanıcı ayarlardan örn. yalnız kampanyaları kapatabilsin.
    assert sender.android_kanali({"type": "push.campaign"}) == "firsatlar"
    assert sender.android_kanali({"type": "push.cekilis_kazandin"}) == "firsatlar"
    assert sender.android_kanali({"type": "push.rez_karar"}) == "rezervasyon"
    assert sender.android_kanali({"type": "push.admin_duyuru"}) == "genel"
    assert sender.android_kanali(None) == "genel"


def test_fcm_govdesi_yalniz_veri_mesaji():
    """Markalı bildirim (tasarım C) her durumda uygulamada çizilsin diye gövde data-only:
    `notification` bloğu olursa arka planda sistem çizer ve özel düzen hiç görünmez."""
    from workers.push_worker import sender

    g = sender.fcm_govdesi("jeton", "Kazandın!", "2 Patates Kızartması",
                           {"type": "push.cekilis_kazandin", "cekilis_id": 7})
    m = g["message"]
    assert "notification" not in m
    assert m["android"] == {"priority": "high"}           # arka planda da hemen teslim
    assert m["data"] == {"type": "push.cekilis_kazandin", "cekilis_id": "7",
                         "title": "Kazandın!", "body": "2 Patates Kızartması", "kanal": "firsatlar"}
