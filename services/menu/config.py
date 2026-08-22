"""
Menu servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (BaseConfig) — Dilim 1'de get_current_user /
require_role için kullanılacak. Buraya sadece Menu'ya özel değeri (kendi veritabanı)
ekliyoruz — auth/business ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class MenuConfig(BaseConfig):
    # Menu'ya özel: kendi veritabanı (database-per-service)
    menu_db_url = os.getenv("MENU_DB_URL")
    # Şehir aggregator'ı: curated menü rafı şehre göre süzülürken business'a "bu ildeki id'ler"
    # diye sorar (menü ile business AYRI DB → menünün şehri işletmeden gelir).
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    # #49 — bir ziyaretle en fazla kaç FARKLI menü öğesi doğrulanabilir.
    # Business servisindeki CHECKIN_MENU_QUOTA ile AYNI env; iki servis de okur çünkü
    # karar burada (sayılacak veri menu_db'de), sınır oradaki ziyarete ait.
    checkin_menu_quota = int(os.getenv("CHECKIN_MENU_QUOTA", "5"))
    # #49 — gösterim eşiği. Business ile AYNI env: iki ekran farklı kural uygulamamalı
    # (işletme sayfasında "doğrulanmış 4.6", yemek sayfasında "3.2" görmek kafa karıştırır).
    trust_min_verified = int(os.getenv("TRUST_MIN_VERIFIED", "3"))


# Servis içinde: from services.menu.config import settings
settings = MenuConfig()
