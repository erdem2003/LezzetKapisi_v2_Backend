"""
Message servisinin ayarları.

Ortak olanlar (JWT, Redis kuyruk/cache, havuz boyutu, internal token) shared/config.py'da.
Buraya YALNIZCA Message'a özel değerler girer.

İki Redis ROLÜ ayrı tutulur (bkz. hafiza/backend.md):
  • redis_queue_url  → Streams (iş kuyruğu, kayıp olmamalı)  — push/KVKK olayları
  • redis_cache_url  → cache + **Pub/Sub** (anlık haber, kaybolabilir)
Pub/Sub'ın kuyruğa değil cache Redis'ine bağlanması bilinçli: WebSocket duyurusu
kaybolursa mesaj kaybolmaz (gerçek kayıt PostgreSQL'de), bu yüzden `noeviction`
garantisine ihtiyacı yoktur.
"""

import os

from shared.config import BaseConfig


class MessageConfig(BaseConfig):
    # Message'a özel: kendi veritabanı (database-per-service)
    message_db_url = os.getenv("MESSAGE_DB_URL")

    # İşletmenin "mesajlaşma açık mı" ayarı business_db'dedir; buradan GÖRÜLEMEZ.
    # Business servisinin internal ucundan HTTP ile sorulur ve kısa süre önbelleklenir.
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    # Ayarın önbellek ömrü (saniye). Kısa: işletme mesajlaşmayı kapattığında
    # kullanıcı en geç bu kadar sonra "kapalı" yanıtını almalı.
    business_setting_ttl = int(os.getenv("MESSAGE_BUSINESS_SETTING_TTL", "60"))

    # Push başlığında gönderenin kullanıcı adı: user_db'de, internal batch ucundan sorulur.
    user_service_url = os.getenv("USER_SERVICE_URL", "http://localhost:8006")

    # WebSocket: boşta kalan bağlantıya ping gönderme aralığı (saniye).
    # Mobil şebekelerde NAT eşlemesi ~2 dk sonra düşüyor; 30 sn güvenli taraf.
    ws_ping_interval = int(os.getenv("MESSAGE_WS_PING_INTERVAL", "30"))


# Servis içinde: from services.message.config import settings
settings = MessageConfig()
