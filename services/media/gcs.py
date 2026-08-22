"""
Google Cloud Storage istemcisi — resim yükleme / silme.

google-cloud-storage BLOKLAYICI (senkron). Async endpoint bunu doğrudan çağırırsa event
loop'u bloklar → router `asyncio.to_thread(...)` ile çağırır.

Kimlik: storage.Client() kimliği GOOGLE_APPLICATION_CREDENTIALS env'indeki JSON key'den
otomatik alır (Application Default Credentials). Kod içinde key basılmaz/verilmez.

Public URL: nesneye https://storage.googleapis.com/<bucket>/<obje> ile erişilir. Bunun
tarayıcıdan görünebilmesi için bucket'ın herkese OKUMA izni olmalı (allUsers → Storage
Object Viewer). Özel tutulacaksa ileride imzalı URL'e (signed URL) geçilir.
"""

from google.cloud import storage
from google.api_core.exceptions import NotFound

from services.media.config import settings

_client: "storage.Client | None" = None


def _bucket():
    """Tek storage.Client örneği (tembel) + bucket handle."""
    global _client
    if _client is None:
        _client = storage.Client()          # kimlik: GOOGLE_APPLICATION_CREDENTIALS
    return _client.bucket(settings.gcs_bucket)


def public_url(object_name: str) -> str:
    return f"https://storage.googleapis.com/{settings.gcs_bucket}/{object_name}"


def upload_image(object_name: str, data: bytes, content_type: str) -> str:
    """Byte'ları bucket'a yükler, public URL döner. (Bloklayıcı — to_thread ile çağrılır.)"""
    blob = _bucket().blob(object_name)
    blob.upload_from_string(data, content_type=content_type)
    return public_url(object_name)


def delete_by_url(url: str) -> None:
    """Verilen URL BİZİM bucket'ımıza aitse ilgili objeyi siler.

    Farklı bucket / biçimdeki URL'leri yok sayar (yanlışlıkla başka şey silinmesin).
    Obje zaten yoksa sessizce geçer (idempotent). Bloklayıcı — to_thread ile çağrılır.
    """
    prefix = f"https://storage.googleapis.com/{settings.gcs_bucket}/"
    if not url.startswith(prefix):
        return
    object_name = url[len(prefix):]
    try:
        _bucket().blob(object_name).delete()
    except NotFound:
        pass  # zaten yok → sorun değil


def delete_prefix(prefix: str) -> int:
    """Bir önekle başlayan TÜM objeleri siler; silinen sayısını döner (#18, KVKK).

    Yüklemeler `profile_photos/{sub_id}/...` altında tutuluyor (bkz. routers/media.py),
    yani bir kimliğin tüm görselleri tek önekte. Silme bu yüzden ayrı bir meta tablosu
    GEREKTİRMEZ — obje adı zaten sahipliği taşıyor.

    ⚠️ Güvenlik: önek boşsa hiçbir şey silinmez. Boş önek bucket'ın TAMAMINI silerdi;
    bu kontrol, çağıran taraftaki bir hatanın felakete dönüşmesini engeller.
    Bloklayıcı — to_thread ile çağrılır. İdempotent: ikinci çağrıda 0 döner."""
    if not prefix or prefix.strip() in ("", "/"):
        return 0
    silinen = 0
    for blob in _client_bucket_list(prefix):
        try:
            blob.delete()
            silinen += 1
        except NotFound:
            pass
    return silinen


def _client_bucket_list(prefix: str):
    """Öneke uyan objeler (tembel liste)."""
    global _client
    if _client is None:
        _client = storage.Client()
    return _client.list_blobs(settings.gcs_bucket, prefix=prefix)


def ping() -> bool:
    """Kimlik/istemci kurulabiliyor mu? /ready için (bucket izni GEREKTİRMEZ)."""
    try:
        _bucket()
        return True
    except Exception:
        return False
