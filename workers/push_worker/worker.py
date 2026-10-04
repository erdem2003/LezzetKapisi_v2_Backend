"""
Push Worker (#13) — stream:push'u tüketir (Redis Streams + Consumer Group).

Döngü, XACK/retry ve DLQ mantığı `shared/consumer.py`'de (dört worker ortak).
Burada yalnızca "bir bildirim işi nasıl yapılır" var — bu dosyanın kendisi
mimarinin iddiasının kanıtı: **yeni bir iş türü eklemek yeni bir stream + ~40 satır.**

İzolasyon: yalnızca stream:push okunur. Bir FCM kesintisi yıldız hesaplamasını
(stream:star) ya da mail gönderimini (stream:mail) DURDURMAZ — "iş türü başına ayrı
stream" kuralının en somut faydası budur.

Teslim: at-least-once → nadiren aynı bildirim iki kez düşebilir. Kabul edilebilir:
bildirimde idempotentlik anahtarı tutmak, çözdüğünden fazla karmaşıklık getirirdi.

5 kez üst üste başarısız olan iş stream:push:dlq'ya taşınır (C3).

Çalıştırma (proje kökünden):
    python -m workers.push_worker.worker
"""

import logging
import socket

from shared.consumer import StreamConsumer
from shared.event_bus import (
    EVENT_PUSH_CAMPAIGN,
    EVENT_PUSH_CEKILIS_IPTAL,
    EVENT_PUSH_CEKILIS_SONUC,
    EVENT_PUSH_CEKILIS_KAZANDIN,
    EVENT_PUSH_ADMIN_DUYURU,
    EVENT_PUSH_CEKILIS_YENI,
    EVENT_PUSH_COMMENT_REPLY,
    EVENT_PUSH_LABELS_READY,
    EVENT_PUSH_NEW_COMMENT,
    EVENT_PUSH_PRICE_CHANGE,
    EVENT_PUSH_DOLULUK_SAKIN,
    EVENT_PUSH_REZ_YENI,
    EVENT_PUSH_REZ_KARAR,
    EVENT_PUSH_REZ_HATIRLATMA,
    EVENT_PUSH_REZ_IPTAL,
    EVENT_PUSH_KARAR_DAVET,
    EVENT_PUSH_KARAR_SONUC,
    STREAM_PUSH,
    EVENT_PUSH_NEW_MESSAGE,
    EVENT_PUSH_FRIEND_REQUEST,
    EVENT_PUSH_FRIEND_ACCEPTED,
)
from shared.logging_setup import setup_logging
from workers.push_worker import auth_client, sender
from workers.push_worker.auth_client import SubjectNotFound
from workers.push_worker.config import settings

setup_logging("push-worker")   # F4: JSON log; is'in request_id'si consumer tarafindan set edilir
log = logging.getLogger("push-worker")

GROUP = "cg-push"
CONSUMER = f"push-worker-{socket.gethostname()}"

# Is turu -> (baslik, metin sablonu). Metin YAYINLAYAN servisten de gelebilir;
# burada yalnizca varsayilan duruyor ki yayinci her seferinde metin yazmak zorunda
# kalmasin ve dil/uslup TEK YERDE dursun.
SABLONLAR = {
    EVENT_PUSH_NEW_COMMENT: (
        "Yeni yorum",
        "İşletmenize yeni bir yorum yapıldı.",
    ),
    EVENT_PUSH_COMMENT_REPLY: (
        "İşletme cevap verdi",
        "Yorumunuza bir cevap geldi.",
    ),
    EVENT_PUSH_LABELS_READY: (
        "Yorum analizi hazır",
        "Yeni yorumun etiketleri çıkarıldı.",
    ),
    EVENT_PUSH_NEW_MESSAGE: (
        "Yeni mesaj",
        "Sana bir mesaj geldi.",
    ),
    EVENT_PUSH_FRIEND_REQUEST: (
        "Arkadaslik istegi",
        "Yeni bir arkadaslik istegin var.",
    ),
    EVENT_PUSH_FRIEND_ACCEPTED: (
        "Istek kabul edildi",
        "Arkadaslik istegin kabul edildi.",
    ),
    EVENT_PUSH_CAMPAIGN: (
        "Yeni kampanya",
        "Değerlendirdiğin bir işletme kampanya açtı.",
    ),
    EVENT_PUSH_CEKILIS_YENI: (
        "Yeni çekiliş",
        "Değerlendirdiğin bir işletme çekiliş başlattı.",
    ),
    EVENT_PUSH_CEKILIS_KAZANDIN: (
        "Kazandın!",
        "Bir çekilişi kazandın, kuponun hazır.",
    ),
    EVENT_PUSH_CEKILIS_IPTAL: (
        "Çekiliş iptal edildi",
        "Katıldığın bir çekiliş işletme tarafından iptal edildi.",
    ),
    EVENT_PUSH_CEKILIS_SONUC: (
        "Çekiliş sonuçlandı",
        "Katıldığın çekiliş yapıldı. Sonucu ve adalet kanıtını görebilirsin.",
    ),
    EVENT_PUSH_ADMIN_DUYURU: (
        "Duyuru",
        "Yönetimden yeni bir duyuru var.",
    ),
    # #61 — genel yedek metin; router (services/menu) her zaman bağlamlı title/body
    # yollar ("İskender Kebap fiyatı %15 düştü."), bu yalnızca onlar eksikse devreye girer.
    EVENT_PUSH_PRICE_CHANGE: (
        "Fiyat değişti",
        "Değerlendirdiğin bir yemeğin fiyatı değişti.",
    ),
    # Faz 10 — yedek metin; business her zaman işletme adıyla title/body yollar.
    EVENT_PUSH_DOLULUK_SAKIN: (
        "Yer açıldı",
        "Takip ettiğin işletme şu an sakin.",
    ),
    # Faz 11 — yedek metinler; business her zaman ayrıntılı title/body yollar.
    EVENT_PUSH_REZ_YENI: ("Yeni rezervasyon", "Rezervasyon listene yeni bir istek geldi."),
    EVENT_PUSH_REZ_KARAR: ("Rezervasyonun güncellendi", "Rezervasyonunun durumu değişti."),
    EVENT_PUSH_REZ_HATIRLATMA: ("Rezervasyonun yaklaşıyor", "Masan birazdan hazır."),
    EVENT_PUSH_REZ_IPTAL: ("Rezervasyon iptal edildi", "Bir müşteri rezervasyonunu iptal etti."),
    # Faz 12 — yedek metinler; message her zaman karar başlığıyla title/body yollar.
    EVENT_PUSH_KARAR_DAVET: ("Nerede yesek?", "Bir arkadaşın seni oylamaya çağırdı."),
    EVENT_PUSH_KARAR_SONUC: ("Karar çıktı", "Nerede yiyeceğiniz belli oldu."),
}


def handle(fields: dict) -> None:
    """Tek bildirimi işler.

    Event: {type, recipient_id, title?, body?, ...data}
      recipient_id : bildirimin gideceği HESAP (user ya da business — ikisi de olabilir)
      title/body   : yayınlayan servis bağlamı biliyorsa yazar; yoksa şablon kullanılır

    KALICI durumlar (sessizce dön → ACK): bilinmeyen tür, alıcı yok, hesap silinmiş,
    cihaz kaydı yok. Bunları tekrar denemek hiçbir şeyi düzeltmez.
    GEÇİCİ durumlar (exception → retry): auth erişilemiyor, FCM 5xx/kota.
    """
    tur = fields.get("type")
    if tur not in SABLONLAR:
        log.warning("Bilinmeyen bildirim turu atlaniyor: %s", tur)
        return                                          # kalıcı → ACK

    alici = fields.get("recipient_id")
    if not alici:
        log.warning("Alicisiz bildirim atlaniyor: %s", tur)
        return                                          # kalıcı → ACK

    try:
        tokens = auth_client.tokens_for(alici)
    except SubjectNotFound:
        log.warning("Hesap yok, bildirim atlaniyor: %s", alici)
        return                                          # kalıcı → ACK

    if not tokens:
        # Cihaz kaydi yok: kullanici hic giris yapmamis ya da bildirimleri kapatmis.
        # Hata DEGIL — sessizce gecilir.
        log.info("Cihaz kaydi yok, bildirim atlandi: %s", alici)
        return

    v_baslik, v_metin = SABLONLAR[tur]
    baslik = fields.get("title") or v_baslik
    metin = fields.get("body") or v_metin

    # data: mobil, bildirime dokununca HANGI EKRANI acacagini buradan bilir.
    veri = {k: v for k, v in fields.items()
            if k not in ("type", "recipient_id", "title", "body")}
    veri["type"] = tur

    olu = sender.gonder(tokens, baslik, metin, veri)     # FCM 5xx → exception → retry
    if olu:
        auth_client.prune(olu)                           # best-effort temizlik

    log.info("Bildirim gonderildi: tur=%s alici=%s cihaz=%d", tur, alici, len(tokens))


def main() -> None:
    if sender.kuru_mod():
        # Gurultu degil UYARI: kuru modda kimse bildirim ALMAZ. Sessizce calissaydi
        # "neden bildirim gelmiyor" sorusunun cevabi loglarda hic gorunmezdi.
        log.warning(
            "KURU MOD: FCM_CREDENTIALS_FILE/FCM_PROJECT_ID tanimli degil. "
            "Bildirimler GONDERILMEYECEK, yalnizca loglanacak.",
        )
    StreamConsumer(
        redis_url=settings.redis_queue_url,
        streams=(STREAM_PUSH,),
        group=GROUP,
        consumer=CONSUMER,
        handler=handle,
        log=log,
    ).run()


if __name__ == "__main__":
    main()
