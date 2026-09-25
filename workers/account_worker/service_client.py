"""
Account Worker'ın HTTP istemcisi: her servisin KENDİ internal silme ucunu çağırır.

NEDEN HTTP (doğrudan SQL değil):
  Worker'ın dört veritabanına birden bağlanması, database-per-service ilkesini tek
  hamlede çöpe atardı: silme mantığı (neyin silineceği, neyin anonimleştirileceği)
  verinin SAHİBİ olan serviste kalmalı. Worker yalnızca SIRAYI yönetir.

HATA DAVRANIŞI (shared/consumer.py sözleşmesi):
  ağ / 5xx  → exception fırlat → iş ACK'lenmez → pending kalır → retry → 5 denemede DLQ.
  404       → silinecek bir şey yok, BAŞARI sayılır (uçlar zaten idempotent).

SIRA ÖNEMLİ Mİ: hayır. Uçlar birbirinden bağımsız ve idempotent; biri patlarsa iş
baştan denenir, önceden silinmiş olanlar ikinci turda 204 döner.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

import requests

from shared.internal_token import internal_headers

from workers.account_worker.config import settings

HTTP_TIMEOUT = 10  # saniye (silme birden çok tabloya dokunuyor; 5 sn dar kalabilir)

log = logging.getLogger("account-worker")


def _sil(url: str) -> None:
    """Tek bir internal silme ucunu çağırır. 404 = zaten yok (başarı sayılır)."""
    resp = requests.delete(url, headers=internal_headers(), timeout=HTTP_TIMEOUT)
    if resp.status_code == 404:
        return
    resp.raise_for_status()          # diğer 4xx/5xx → exception → retry


def purge(sub_id: str, role: str) -> None:
    """Bir kimliğin tüm servislerdeki izini siler.

    role'e göre AYRIM YAPILMAZ (iki uç da idempotent ve rol dışı kayıt zaten yok):
    bir kullanıcı hesabının işletme profili olmadığı için business ucu 204 döner.
    Rol'e göre dallanmak, ileride rol değişirse sessizce eksik silmeye yol açardı.

    Beş uç PARALEL çağrılır (mimari denetim bulgusu: sıralı hâliyle en kötü durumda
    ~4×HTTP_TIMEOUT sürüyordu VE ilk hata sonraki uçların hiç denenmesini engelliyordu).
    Uçlar birbirinden bağımsız ve idempotent olduğu için sıralamanın hiçbir anlamı yok;
    paralelde biri patlasa bile diğer üçü yine de denenir, yalnızca en yavaş uç kadar sürer."""
    hedefler = [
        f"{settings.user_service_url}/user-api/internal/users/{sub_id}",
        f"{settings.business_service_url}/business-api/internal/businesses/{sub_id}",
        f"{settings.menu_service_url}/menu-api/internal/menu/by-owner/{sub_id}",
        f"{settings.media_service_url}/media/internal/objects/{sub_id}",
        f"{settings.message_service_url}/message-api/internal/accounts/{sub_id}",
    ]
    with ThreadPoolExecutor(max_workers=len(hedefler)) as executor:
        gelecekler = {executor.submit(_sil, url): url for url in hedefler}
        ilk_hata: Exception | None = None
        for gelecek, url in gelecekler.items():
            try:
                gelecek.result()
                log.info("Silindi: %s", url)
            except Exception as e:  # noqa: BLE001 — hepsi denensin, hatayı sonda fırlat
                log.warning("Silme başarısız: %s (%s)", url, e)
                ilk_hata = ilk_hata or e
    if ilk_hata is not None:
        raise ilk_hata  # consumer.py: exception → ACK'lenmez → retry (idempotent, güvenli)
