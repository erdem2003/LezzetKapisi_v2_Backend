"""
Gömülü worker'lar — worker döngüsünü, event'i ÜRETEN servisin süreci içinde çalıştırır.

NEDEN VAR: Render'ın ücretsiz planında "background worker" tipi yoktur; yalnızca web
service ücretsizdir. Worker'ları ayrı süreç olarak çalıştıramadığımız ortamlarda
(ücretsiz bulut dağıtımı) bu modül devreye girer.

NE DEĞİŞTİRMEZ: worker kodunun kendisi. Her worker'ın `main()` fonksiyonu aynen
çağrılır; Redis Streams + consumer group + DLQ + retry mantığı `shared/consumer.py`de
olduğu gibi kalır. Docker/K8s dağıtımında bu modül HİÇ ÇALIŞMAZ (env boş olur) ve
worker'lar eskisi gibi kendi konteynerlerinde durur.

NEDEN THREAD: `StreamConsumer` senkron `redis` istemcisi kullanır ve `xreadgroup`
5 saniye bloklar. Aynı event loop'ta koşsaydı FastAPI'nin isteklerini de bloklardı.
Bu yüzden her worker kendi daemon thread'inde döner. Çekiliş worker'ı tek istisna:
`async def main()` olduğu için kendi thread'inde kendi event loop'unu kurar.

KULLANIM (env ile):
    GOMULU_WORKERLAR=rating,push,cekilis      # business servisinde
    GOMULU_WORKERLAR=mail                     # auth servisinde
    GOMULU_WORKERLAR=account                  # user servisinde
    GOMULU_WORKERLAR=                         # (boş/tanımsız) → hiçbir şey yapmaz

BEDELİ: worker artık servisten bağımsız ölçeklenmez ve servis uykudayken kuyruk
beklemede kalır. Event'i zaten aynı servisin HTTP isteği ürettiği için pratikte
gecikme oluşmaz; istisna, zamanlanmış çekilişi yoklayan cekilis worker'ıdır.
"""

import logging
import threading
import time
from importlib import import_module

log = logging.getLogger("gomulu-worker")

# ad -> (modül yolu, async mı)
WORKER_MODULLERI: dict[str, tuple[str, bool]] = {
    "rating": ("workers.rating_worker.worker", False),
    "mail": ("workers.mail_worker.worker", False),
    "push": ("workers.push_worker.worker", False),
    "account": ("workers.account_worker.worker", False),
    "nlp": ("workers.nlp_worker.worker", False),
    "cekilis": ("workers.cekilis_worker.worker", True),
    "audit": ("workers.audit_worker.worker", False),     # Faz 9 — admin denetim kaydı
}

# Çöken bir worker'ın thread'i sessizce ölmesin: yeniden başlatma bekleme süresi.
YENIDEN_BASLAMA_SN = 5


def _kosucu(ad: str, modul_yolu: str, asenkron: bool) -> None:
    """Worker'ın main()'ini çalıştırır; çökerse bekleyip yeniden başlatır.

    `StreamConsumer.run()` sonsuz döngüdür ve Redis bağlantısı koparsa exception
    fırlatır. Ayrı konteynerde bunu Docker'ın `restart` politikası toparlıyordu;
    gömülü modda o rolü bu döngü üstlenir.
    """
    while True:
        try:
            main = import_module(modul_yolu).main
            if asenkron:
                import asyncio

                asyncio.run(main())
            else:
                main()
        except Exception:
            log.exception("Gomulu worker cokti, %d sn sonra yeniden baslatilacak: %s",
                          YENIDEN_BASLAMA_SN, ad)
        else:
            log.warning("Gomulu worker dongusu beklenmedik sekilde bitti: %s", ad)
        time.sleep(YENIDEN_BASLAMA_SN)


def gomulu_workerlari_baslat(adlar: str | None) -> list[str]:
    """Virgülle ayrılmış worker adlarını daemon thread olarak başlatır.

    Döndürdüğü liste başlatılan worker adlarıdır (log ve test için).
    """
    if not adlar:
        return []

    baslatilanlar: list[str] = []
    for ham in adlar.split(","):
        ad = ham.strip().lower()
        if not ad:
            continue
        if ad not in WORKER_MODULLERI:
            log.error("Bilinmeyen gomulu worker adi, atlandi: %s", ad)
            continue

        modul_yolu, asenkron = WORKER_MODULLERI[ad]
        # daemon=True: servis kapanırken worker thread'i süreci ayakta tutmasın.
        threading.Thread(
            target=_kosucu, args=(ad, modul_yolu, asenkron),
            name=f"gomulu-{ad}", daemon=True,
        ).start()
        baslatilanlar.append(ad)

    if baslatilanlar:
        log.info("Gomulu worker'lar baslatildi: %s", ",".join(baslatilanlar))
    return baslatilanlar
