"""
C3 — DLQ (ölü mektup kuyruğu) davranışı.

Bu testler GERÇEK Redis'e bağlanır (docker compose'daki kuyruk Redis'i, 6380).
Sahte Redis kullanılmadı çünkü test edilen şeyin özü Redis'in KENDİ davranışı:
teslim sayacı (`times_delivered`) PEL'de Redis tarafından tutuluyor, bizim
kodumuzda değil. Sahte bir istemcide bu sayaç doğru artmayabilirdi.

Redis kapalıysa testler atlanır (skip) — kırmızı vermez.
"""

import logging
import uuid

import pytest
import redis as redis_lib

from shared.consumer import StreamConsumer
from shared.event_bus import dlq_name

QUEUE_URL = "redis://localhost:6380/1"
GROUP = "cg-test"
CONSUMER = "test-consumer"

log = logging.getLogger("dlq-test")


@pytest.fixture
def r():
    """Kuyruk Redis'i. Erişilemezse test atlanır."""
    client = redis_lib.from_url(QUEUE_URL, decode_responses=True)
    try:
        client.ping()
    except redis_lib.exceptions.RedisError:
        pytest.skip("Kuyruk Redis'i (localhost:6380) çalışmıyor — DLQ testleri atlandı.")
    return client


@pytest.fixture
def stream(r):
    """Her test için TEKİL stream adı; sonunda kendisi ve DLQ'su silinir.

    Gerçek stream adları (stream:mail vb.) BİLEREK kullanılmıyor: testler
    geliştirme kuyruğundaki işlere dokunmamalı.
    """
    ad = f"test:c3:{uuid.uuid4().hex[:8]}"
    yield ad
    r.delete(ad, dlq_name(ad))


def tuketici(r, stream, handler, max_deneme=3) -> StreamConsumer:
    """Testlik tüketici: bekleme yok (idle=0, block=10ms) → tick() anında döner."""
    c = StreamConsumer(
        client=r,
        streams=stream,
        group=GROUP,
        consumer=CONSUMER,
        handler=handler,
        log=log,
        block_ms=10,
        idle_retry_ms=0,     # pending işi beklemeden devral (gerçekte 60 sn)
        max_deneme=max_deneme,
    )
    c.ensure_groups()
    return c


def pending_sayisi(r, stream) -> int:
    return r.xpending(stream, GROUP)["pending"]


# ---------------------------------------------------------------------------
def test_basarili_is_hemen_acklenir(r, stream):
    islenenler = []
    r.xadd(stream, {"type": "deneme", "value": "42"})

    tuketici(r, stream, islenenler.append).tick()

    assert len(islenenler) == 1
    assert islenenler[0]["value"] == "42"
    assert pending_sayisi(r, stream) == 0        # ACK'lendi
    assert r.xlen(dlq_name(stream)) == 0         # DLQ'ya gitmedi


def test_gecici_hata_tekrar_denenir_ve_duzelir(r, stream):
    """İlk denemede patlayan iş, ikinci turda başarılı olunca DLQ'ya GİTMEZ.

    Asıl senaryo: SMTP birkaç saniye kapalı → sonra açılıyor.
    """
    deneme = {"n": 0}

    def bir_kez_patla(fields):
        deneme["n"] += 1
        if deneme["n"] == 1:
            raise ConnectionError("SMTP gecici olarak kapali")

    c = tuketici(r, stream, bir_kez_patla)
    r.xadd(stream, {"type": "deneme"})

    c.tick()                                     # 1. teslim → hata → pending
    assert pending_sayisi(r, stream) == 1

    c.tick()                                     # 2. teslim (xautoclaim) → başarı
    assert deneme["n"] == 2
    assert pending_sayisi(r, stream) == 0
    assert r.xlen(dlq_name(stream)) == 0


def test_kalici_hata_max_denemeden_sonra_dlq_ya_tasinir(r, stream):
    """Hep patlayan iş 3 denemeden sonra DLQ'ya taşınır ve ana kuyruktan düşer.

    C3'ün çözdüğü sorun tam olarak bu: bu iş DLQ olmadan 60 saniyede bir
    SONSUZA KADAR denenirdi.
    """
    deneme = {"n": 0}

    def hep_patla(fields):
        deneme["n"] += 1
        raise ValueError("gecersiz alici adresi")

    c = tuketici(r, stream, hep_patla, max_deneme=3)
    r.xadd(stream, {"type": "mail.verification", "email": "yok@ornek.com", "code": "123456"})

    for _ in range(3):
        c.tick()

    assert deneme["n"] == 3                      # tam 3 kez denendi
    assert pending_sayisi(r, stream) == 0        # ana kuyruktan çıktı
    assert r.xlen(dlq_name(stream)) == 1         # kaybolmadı, DLQ'ya kondu

    # sonraki turlar boşa çalışmaz — iş artık ana kuyrukta yok
    c.tick()
    assert deneme["n"] == 3


def test_dlq_kaydi_orijinal_isi_ve_hatayi_tasir(r, stream):
    """DLQ'daki kayıt tek başına teşhis için yeterli olmalı."""
    def hep_patla(fields):
        raise ValueError("gecersiz alici adresi")

    c = tuketici(r, stream, hep_patla, max_deneme=2)
    r.xadd(stream, {"type": "mail.verification", "email": "yok@ornek.com", "code": "123456"})

    c.tick()
    c.tick()

    _msg_id, kayit = r.xrange(dlq_name(stream))[0]

    # orijinal iş duruyor → düzeltip yeniden işlenebilir
    assert kayit["type"] == "mail.verification"
    assert kayit["email"] == "yok@ornek.com"
    # ...AMA sırlar hariç (güvenlik denetimi 2026-09-25): DLQ ve ERROR logu okuyabilen biri
    # doğrulama koduyla hesap doğrulayabiliyordu. Kod 10 dk'da geçersiz; yeniden oynatmak anlamsız.
    assert kayit["code"] == "***"

    # teşhis alanları
    assert kayit["dlq_stream"] == stream
    assert kayit["dlq_deneme"] == "2"
    assert "gecersiz alici adresi" in kayit["dlq_hata"]
    assert kayit["dlq_zaman"]


def test_kalici_sorunda_handler_sessizce_donerse_acklenir(r, stream):
    """Handler sözleşmesi: kalıcı sorunda exception DEĞİL, sessiz dönüş.

    Örn. 'bilinmeyen iş türü' — tekrar denemek düzeltmez, DLQ'ya koymanın da
    anlamı yok; iş ACK'lenip düşer.
    """
    def sessizce_atla(fields):
        return

    r.xadd(stream, {"type": "bilinmeyen"})
    tuketici(r, stream, sessizce_atla).tick()

    assert pending_sayisi(r, stream) == 0
    assert r.xlen(dlq_name(stream)) == 0
