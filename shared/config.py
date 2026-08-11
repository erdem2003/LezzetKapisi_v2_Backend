"""
Ayarlar — .env dosyasındaki değerleri okuyup düz bir class'a koyar.

Mantık çok basit:
  1. load_dotenv()  -> kök .env dosyasını hafızaya yükler.
  2. os.getenv("X") -> o dosyadaki X satırının değerini okur.
  3. Değerleri BaseConfig class'ına koyarız, her yerden kullanırız.

Not: os.getenv, değeri ister .env dosyasından ister (production'da) K8s'ten
alır — kod farkı bilmez. Bu yüzden kod hiçbir zaman .env dosyasına bağlı değil.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Bu dosya shared/ içinde; bir üstü proje kökü. Oradaki .env'i yükle.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


class BaseConfig:
    """Tüm servislerin ortak kullandığı ayarlar (JWT + kuyruk)."""
    jwt_secret = os.getenv("JWT_SECRET")
    jwt_algorithm = os.getenv("JWT_ALGORITHM", "HS256")   # 2. değer = yoksa varsayılan
    access_token_ttl_min = int(os.getenv("ACCESS_TOKEN_TTL_MIN", "15"))
    refresh_token_ttl_days = int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "30"))

    # Kuyruk (Redis Streams) — event yayınlayan/tüketen servisler kullanır (shared/event_bus.py).
    # Yalnızca ihtiyacı olan servis okur; kullanmayan (ör. şu anki auth) yok sayar.
    redis_queue_url = os.getenv("REDIS_QUEUE_URL")

    # Cache (Redis, allkeys-lru) — sık okunan statik veri (geo vb.). Best-effort (shared/cache.py).
    # Kullanmayan servis yok sayar; erişilemezse istekler kaynağa (DB) düşer.
    redis_cache_url = os.getenv("REDIS_CACHE_URL")

    # Veritabanı bağlantı havuzu boyutu (shared/db.py). Dört servis de aynı env'i
    # okuyordu; tek yere alındı. DSN servise ÖZELDİR (database-per-service), havuz
    # ayarı ortaktır.
    db_pool_min = int(os.getenv("DB_POOL_MIN", "1"))
    db_pool_max = int(os.getenv("DB_POOL_MAX", "10"))

    # Servisler-arası paylaşılan sır (shared/internal_auth.py).
    # internal/* uçlarını çağıran taraf başlıkta gönderir, çağrılan taraf doğrular.
    # Mobil uygulamada ASLA bulunmaz — yalnızca backend bileşenleri bilir.
    internal_token = os.getenv("INTERNAL_TOKEN")
