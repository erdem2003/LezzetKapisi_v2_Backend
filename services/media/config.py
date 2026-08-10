"""
Media servisinin ayarları.

Kullandığı env:
  - GCS_BUCKET                      → yüklenecek Google Cloud Storage bucket adı
  - GOOGLE_APPLICATION_CREDENTIALS  → servis hesabı JSON key yolu (google-cloud-storage
                                      bunu OTOMATİK okur; kodda ayrıca vermeye gerek yok)
  - MAX_UPLOAD_MB                   → yüklenebilecek en büyük dosya (varsayılan 5 MB)
"""

import os

from shared.config import BaseConfig


class MediaConfig(BaseConfig):
    gcs_bucket = os.getenv("GCS_BUCKET")
    max_upload_mb = int(os.getenv("MAX_UPLOAD_MB", "5"))


settings = MediaConfig()
