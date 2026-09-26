"""
Business servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (Dilim 1'de token doğrulaması / get_current_user
için kullanılacak). Buraya sadece Business'a özel değeri (kendi veritabanı) ekliyoruz —
auth ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class BusinessConfig(BaseConfig):
    # Business'a özel: kendi veritabanı (database-per-service)
    business_db_url = os.getenv("BUSINESS_DB_URL")

    # #51 — çekiliş açılırken menu_id'nin bu işletmeye ait + aktif olduğunu doğrulamak
    # için Menu servisinin internal ucu çağrılır (menu.py'deki business_service_url'in
    # ters yönü). Menü business_db'de YOK (database-per-service) — cross-DB JOIN yerine
    # internal HTTP.
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    # Faz 8 (#65) — "arkadaslarinin puani" icin arkadas id listesi.
    # BAGIMLILIK FAIL-SOFT: message dusse bile isletme sayfasi acilir (bkz. message_client).
    message_service_url = os.getenv("MESSAGE_SERVICE_URL", "http://localhost:8007")

    # #51 — çekiliş doğrulama ekranı kazananları ham UUID olarak listeliyordu; işletme
    # sahibi 64 karakterlik kimliklerden kimin kazandığını anlayamıyordu. Kullanıcı adı
    # ve fotoğrafı user_db'de, çekiliş business_db'de → aynı gerekçe, aynı çözüm:
    # cross-DB JOIN yerine User servisinin internal ucu. BEST-EFFORT çağrılır
    # (erişilemezse ekran ham kimliğe düşer, doğrulama matematiği etkilenmez).
    user_service_url = os.getenv("USER_SERVICE_URL", "http://localhost:8006")
    # Faz 10 — çalışan kimliği auth'ta açılır/silinir (iç uç).
    auth_service_url = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")

    # --- #46-#49 Kademeli güven ayarları ---
    # Hepsi env'den: bunlar SAHA ayarıdır, kod sabiti değil. Yarıçap şehir dokusuna
    # (İstanbul'da 150 m ≠ Konya'da 150 m), pencere kullanıcı alışkanlığına göre değişir.
    checkin_radius_m = int(os.getenv("CHECKIN_RADIUS_M", "150"))
    # 150 m: bir binanın ve kaldırımının kapsandığı, GPS'in şehir içi hata payını
    # (±20-50 m) tolere eden aralık. #23'ten devralındı.
    checkin_window_hours = int(os.getenv("CHECKIN_WINDOW_HOURS", "24"))
    # 24 saat: öğle yiyip akşam yazan da, ertesi sabah yazan da yetişir.
    checkin_dwell_minutes = int(os.getenv("CHECKIN_DWELL_MINUTES", "5"))
    # Bekleme: "önünden geçerken dokunma"yı keser — arabayla geçen kişi 5 dk sonra
    # orada değildir. Demo/dev .env'inde 0 yapılabilir (jüri önünde beklenmez).
    checkin_menu_quota = int(os.getenv("CHECKIN_MENU_QUOTA", "5"))
    # Bir masada 5 çeşitten fazla yenmez; tek ziyaretle tüm menüyü puanlamayı keser.
    checkin_max_accuracy_m = int(os.getenv("CHECKIN_MAX_ACCURACY_M", "100"))
    # "2 km yanılabilirim" diyen bir konum, 150 m iddiası taşıyamaz.
    trust_min_verified = int(os.getenv("TRUST_MIN_VERIFIED", "3"))
    # Eşik: 1 doğrulanmış 5 yıldızın 40 gerçek oyu gölgeleyip "5.0" göstermesi,
    # doğrulamayı güven aracı olmaktan çıkarıp YENİ BİR MANİPÜLASYON ARACINA çevirirdi.


# Servis içinde: from services.business.config import settings
settings = BusinessConfig()
