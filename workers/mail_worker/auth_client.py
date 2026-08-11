"""
Auth servisinin internal ucundan sub_id → email çözer.

  404      → kimlik yok (silinmiş olabilir) → CredentialNotFound (iş KALICI olarak atlanır)
  ağ / 5xx → exception (worker iş'i ACK'lemez → pending kalır → sonra retry)
"""

import requests

from shared.internal_token import internal_headers

from workers.mail_worker.config import settings

HTTP_TIMEOUT = 5  # saniye


class CredentialNotFound(Exception):
    """Auth'ta bu id ile kimlik yok → iş tekrar denenmez, atlanır."""


def get_email_by_id(sub_id: str) -> str:
    """Verilen sub_id'nin e-postasını döner."""
    url = f"{settings.auth_service_url}/auth/internal/credentials/{sub_id}"
    resp = requests.get(url, headers=internal_headers(), timeout=HTTP_TIMEOUT)
    if resp.status_code == 404:
        raise CredentialNotFound(sub_id)
    resp.raise_for_status()          # diğer 4xx/5xx → exception → retry
    return resp.json()["email"]
