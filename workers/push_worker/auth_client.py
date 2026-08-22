"""
Auth servisinin internal ucundan subject_id -> cihaz jetonlari.

Worker BASKA SERVISIN DB'sine DOKUNMAZ (mikroservis kurali): device_tokens tablosu
auth_db'de, buradan yalniz HTTP ile okunur.

  404      -> hesap yok (silinmis olabilir) -> SubjectNotFound (is KALICI atlanir)
  ag / 5xx -> exception (is ACK'lenmez -> pending kalir -> retry)
"""

import requests

from shared.internal_token import internal_headers

from workers.push_worker.config import settings

HTTP_TIMEOUT = 5  # saniye


class SubjectNotFound(Exception):
    """Auth'ta bu id ile hesap yok -> is tekrar denenmez, atlanir."""


def tokens_for(subject_id: str) -> list[str]:
    """Hesabin kayitli cihaz jetonlari (bos liste olabilir: kullanici bildirimi kapatmis)."""
    url = f"{settings.auth_service_url}/auth/internal/device-tokens/{subject_id}"
    resp = requests.get(url, headers=internal_headers(), timeout=HTTP_TIMEOUT)
    if resp.status_code == 404:
        raise SubjectNotFound(subject_id)
    resp.raise_for_status()
    return resp.json().get("tokens", [])


def prune(tokens: list[str]) -> None:
    """FCM'in "gecersiz" dedigi jetonlari auth'a bildirir (temizlensin).

    Best-effort: temizlik basarisiz olursa is BASARISIZ SAYILMAZ — bildirim zaten
    gonderildi; olu jeton bir dahaki sefere yine bildirilir."""
    if not tokens:
        return
    try:
        requests.post(
            f"{settings.auth_service_url}/auth/internal/device-tokens/prune",
            json=tokens, headers=internal_headers(), timeout=HTTP_TIMEOUT,
        )
    except Exception:
        pass
