"""
Push gönderimi — FCM (Firebase Cloud Messaging) HTTP v1.

⚠️ "FIREBASE YOK" KURALIYLA ÇELİŞİYOR MU? Hayır, ve bu ayrım jüriye açıklanabilmeli:

    Yasaklanan  : Firebase'in VERİ katmanı — Auth (kimlik), Firestore (veritabanı),
                  Storage (dosya). v1'in bağımlılığı buydu ve v2'de tamamen kaldırıldı.
    Kullanılan  : FCM yalnızca bir TAŞIYICI. Veri tutmaz, sorgulanmaz, kimlik doğrulamaz.
                  Bildirimin Google'ın sunucularından telefona ulaşmasını sağlar.

Alternatifi WebSocket/SSE'dir ama uygulama KAPALIYKEN çalışmaz — bildirimin varlık
sebebi tam olarak o durumdur. Android'de arka plan bildirimi için pratikte tek yol FCM.

--- KURU MOD ---
Kimlik bilgisi (FCM_CREDENTIALS_FILE) yoksa worker "kuru mod"da çalışır: gönderimi
LOGLAR, gerçekten göndermez. Böylece akışın tamamı — event → worker → jeton çözümü →
gönderim — Firebase projesi açılmadan da uçtan uca denenebilir ve test edilebilir.
Kimlik bilgisi eklendiği anda kod değişmeden gerçek gönderime geçer.
"""

import json
import logging
import time

import requests

from workers.push_worker.config import settings

log = logging.getLogger("push-worker")

FCM_URL = "https://fcm.googleapis.com/v1/projects/{proje}/messages:send"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
HTTP_TIMEOUT = 10

# FCM'in "bu jeton artik gecersiz" dedigi durumlar. Bunlari SILMEK gerekiyor;
# diger hatalar (kota, gecici kesinti) TEKRAR DENENMELI — ikisini karistirmak
# ya olu jetonlari sonsuza kadar denemek ya da gecerli cihazlari silmek demek.
OLU_JETON_KODLARI = {"UNREGISTERED", "INVALID_ARGUMENT"}

_token_onbellek: dict = {"deger": None, "bitis": 0.0}


def _erisim_jetonu() -> str:
    """Servis hesabından OAuth2 erişim jetonu (1 saat geçerli, önbellekli)."""
    from google.oauth2 import service_account          # yalnız gerçek modda gerekli
    import google.auth.transport.requests

    simdi = time.time()
    if _token_onbellek["deger"] and simdi < _token_onbellek["bitis"]:
        return _token_onbellek["deger"]

    kimlik = service_account.Credentials.from_service_account_file(
        settings.fcm_credentials_file, scopes=[SCOPE],
    )
    kimlik.refresh(google.auth.transport.requests.Request())
    _token_onbellek["deger"] = kimlik.token
    # 5 dk erken yenile: jeton tam sınırda expire olup 401 almayalım.
    _token_onbellek["bitis"] = simdi + 3300
    return kimlik.token


def kuru_mod() -> bool:
    return not (settings.fcm_credentials_file and settings.fcm_project_id)


MESAJ_KANALI_TURLERI = {"push.new_message", "push.friend_request", "push.friend_accepted",
                        "push.karar_davet", "push.karar_sonuc"}
REZERVASYON_TURLERI = {"push.rez_yeni", "push.rez_iptal", "push.rez_karar", "push.rez_hatirlatma"}
FIRSAT_TURLERI = {"push.cekilis_yeni", "push.cekilis_kazandin", "push.cekilis_sonuc",
                  "push.cekilis_iptal", "push.campaign"}



def android_kanali(veri: dict | None) -> str:
    """Bildirimin düşeceği Android kanalı (mobildeki BildirimKanallari ile aynı adlar).
    Kullanıcı ayarlardan türe göre (örn. yalnız kampanyaları) kapatabilsin diye ayrı kanallar."""
    tur = (veri or {}).get("type")
    if tur in MESAJ_KANALI_TURLERI:
        return "mesajlar"
    if tur in REZERVASYON_TURLERI:
        return "rezervasyon"
    if tur in FIRSAT_TURLERI:
        return "firsatlar"
    return "genel"


def fcm_govdesi(token: str, baslik: str, metin: str, veri: dict | None = None) -> dict:
    """FCM v1 gövdesi — YALNIZ VERİ (data-only) mesajı.

    Neden `notification` bloğu YOK (2026-10-04, markalı bildirim tasarımı C): o blok varken
    uygulama arka plandayken/kapalıyken bildirimi SİSTEM çizer ve mobilin özel düzeni
    (Tadım'lı kart) hiç devreye girmez. Data-only + priority=high ile `onMessageReceived`
    her durumda çalışır, çizimi uygulama yapar. Başlık/metin bu yüzden `data` içinde gider;
    kanal ve "aynı sohbetin bildirimi öncekinin yerine geçsin" kuralı mobilde uygulanır.
    Bilinen bedel: kullanıcı uygulamayı "zorla durdur" yaparsa mesaj teslim edilmez
    (FCM o durumda notification mesajını da teslim etmez)."""
    data = {k: str(v) for k, v in (veri or {}).items()}
    data["title"] = baslik
    data["body"] = metin
    data["kanal"] = android_kanali(veri)
    return {"message": {"token": token, "data": data, "android": {"priority": "high"}}}


def gonder(tokens: list[str], baslik: str, metin: str, veri: dict | None = None) -> list[str]:
    """Bildirimi gönderir. Döner: GEÇERSİZ olduğu anlaşılan jetonlar (silinecekler).

    Hata ayrımı bilinçli:
      · ölü jeton  → listeye eklenir, iş BAŞARILI sayılır (silinsin, tekrar denenmesin)
      · geçici hata → exception fırlatılır → consumer retry eder, 5. denemede DLQ
    """
    if not tokens:
        return []

    if kuru_mod():
        # Kuru mod: gercekten gondermez ama akisin calistigini KANITLAR.
        log.info(
            "KURU MOD push: %d cihaz | %s | %s", len(tokens), baslik, metin,
            extra={"push_cihaz": len(tokens), "push_baslik": baslik},
        )
        return []

    yetki = {"Authorization": f"Bearer {_erisim_jetonu()}"}
    url = FCM_URL.format(proje=settings.fcm_project_id)
    olu: list[str] = []

    for token in tokens:
        govde = fcm_govdesi(token, baslik, metin, veri)
        resp = requests.post(url, headers=yetki, json=govde, timeout=HTTP_TIMEOUT)

        if resp.status_code == 200:
            continue

        try:
            hata = resp.json().get("error", {})
            durum = hata.get("status", "")
        except (ValueError, json.JSONDecodeError):
            durum = ""

        if resp.status_code in (400, 404) or durum in OLU_JETON_KODLARI:
            log.info("olu jeton silinecek: %s (%s)", token[:12], durum or resp.status_code)
            olu.append(token)
            continue

        # Gecici hata: 401 (jeton bayat), 429 (kota), 5xx. Retry ETSIN.
        raise RuntimeError(f"FCM gonderim hatasi {resp.status_code}: {resp.text[:200]}")

    return olu
