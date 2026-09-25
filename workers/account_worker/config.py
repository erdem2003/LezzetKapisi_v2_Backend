"""
Account Worker ayarları (#18).

Kullandığı env:
  - REDIS_QUEUE_URL (BaseConfig'ten)  → stream:account_deleted tüketmek için
  - USER_SERVICE_URL                   → profil + favori silme internal ucu
  - BUSINESS_SERVICE_URL               → işletme profili + oy silme, yorum anonimleştirme
  - MENU_SERVICE_URL                   → menü öğeleri + oy silme, yorum anonimleştirme
  - MEDIA_SERVICE_URL                  → yüklenen görsellerin silinmesi (GCS)
  - MESSAGE_SERVICE_URL                → arkadaşlık/istek silme, mesaj anonimleştirme (Faz 8)

Worker HİÇBİR veritabanına bağlanmaz — sahibinin internal ucunu HTTP ile çağırır
(database-per-service; Rating/NLP Worker deseninin aynısı).
"""

import os

from shared.config import BaseConfig


class AccountWorkerConfig(BaseConfig):
    user_service_url = os.getenv("USER_SERVICE_URL", "http://localhost:8006")
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    media_service_url = os.getenv("MEDIA_SERVICE_URL", "http://localhost:8003")
    # Faz 8: arkadaslik/istek silme + mesaj gonderen anonimlestirme
    message_service_url = os.getenv("MESSAGE_SERVICE_URL", "http://localhost:8007")


settings = AccountWorkerConfig()
