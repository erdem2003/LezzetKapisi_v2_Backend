"""
User servisinin ayarları.

Ortak JWT ayarları shared/config.py'da (BaseConfig) — get_current_user / require_role
için (Dilim 1'de kullanılacak). Buraya sadece User'a özel değeri (kendi veritabanı)
ekliyoruz — auth/business/menu ile aynı basit mantık: os.getenv.
"""

import os
from shared.config import BaseConfig


class UserConfig(BaseConfig):
    # User'a özel: kendi veritabanı (database-per-service)
    user_db_url = os.getenv("USER_DB_URL")
    # #34 — Kullanici istatistigi TOPLAYICI bir uctur: sayaclar business_db ve
    # menu_db'de, User Service onlari GOREMEZ (database-per-service). Iki servisin
    # internal ucundan HTTP ile toplanir.
    #
    # BAGIMLILIK YARATIYOR (bilincli): business ya da menu duserse istatistik EKSIK
    # doner — ama uc CALISMAYA DEVAM EDER (asagidaki fail-soft'a bak). Alternatifi
    # (event'le user_db'ye kopyalamak) yeni bir stream, yeni bir worker ve yeni bir
    # tutarsizlik kaynagi demekti; bir profil ekrani icin agir.
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    # Odullu reklam: istemcinin odulu KENDISININ talep etmesine izin (POST /odul/talep).
    # VARSAYILAN KAPALI: canlida odul YALNIZ Google'in imzali SSV callback'iyle verilir;
    # aksi halde reklam izlemeden istek atan herkes kredi basardi. Test reklam
    # birimlerinde SSV cagrisi gelmedigi icin yerelde (docker-compose) acilir.
    odul_istemci_talebi = os.getenv("ODUL_ISTEMCI_TALEBI", "false").strip().lower() in ("1", "true", "yes", "on")


# Servis içinde: from services.user.config import settings
settings = UserConfig()
