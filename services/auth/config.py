"""
Auth servisinin ayarları.

Ortak ayarlar (JWT, kuyruk/cache Redis, internal token) shared/config.py'da.
Buraya sadece Auth'a özel değerleri ekliyoruz — aynı basit mantıkla: os.getenv.

NOT (C2): SMTP ayarları BURADA YOK. Auth artık e-posta göndermiyor, yalnızca
stream:mail'e iş bırakıyor; SMTP'ye tek dokunan Mail Worker. Bunun pratik faydası:
Auth pod'una SMTP secret'ı verilmesi gerekmiyor (sır yüzeyi küçülür).
"""

import os
from shared.config import BaseConfig

class AuthConfig(BaseConfig):
    # Auth'a özel: kendi veritabanı (her servisin kendi DB'si var)
    auth_db_url = os.getenv("AUTH_DB_URL")
    # #63 — native gözlemlenebilirlik özeti (admin/metrics-ozet) Prometheus'u burada sorgular.
    # Compose ağı içi DNS adı; dışarıya hiç açılmaz (Grafana/queue-exporter zaten aynı adı kullanıyor).
    prometheus_url = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")

    # Faz 9 — admin toplayıcısı: diğer servislerin iç admin uçları (kullanıcı özeti, sayılar,
    # sağlık). Compose/K8s'te Service DNS, Render'da public adres (render.yaml) — IP yok.
    user_service_url = os.getenv("USER_SERVICE_URL", "http://localhost:8006")
    business_service_url = os.getenv("BUSINESS_SERVICE_URL", "http://localhost:8002")
    menu_service_url = os.getenv("MENU_SERVICE_URL", "http://localhost:8005")
    message_service_url = os.getenv("MESSAGE_SERVICE_URL", "http://localhost:8007")
    media_service_url = os.getenv("MEDIA_SERVICE_URL", "http://localhost:8003")
    chatbot_service_url = os.getenv("CHATBOT_SERVICE_URL", "http://localhost:8008")
    # IP özeti (kayıt) için HMAC anahtarı; boşsa JWT sırrından türetilir (auth.py::_ip_ozeti).
    ip_hash_secret = os.getenv("IP_HASH_SECRET", "")

    # Google ile giriş: kimlik jetonunun `aud` alanı bu istemci kimliklerinden biri olmalı
    # (Google Cloud'daki WEB OAuth istemcisi; virgülle birden çok verilebilir). Boşsa uç 503.
    google_client_ids = [x.strip() for x in os.getenv("GOOGLE_CLIENT_IDS", "").split(",") if x.strip()]

    # #20 — yakılmış refresh token bu kadar saniye içinde tekrar gelirse ve ardılı hiç
    # kullanılmamışsa "kaybolan yanıt tekrarı" sayılır; aynı ardıl döner, oturumlar kapanmaz.
    # Kısa tutulur: pencere, çalınmış bir kopyanın yeni zincire ortak olabileceği süredir.
    # (Cihaz testinde kayıp yanıt ile tekrar arası 37 sn ölçüldü.)
    refresh_tekrar_penceresi_sn = int(os.getenv("REFRESH_TEKRAR_PENCERESI_SN", "120"))

    # Faz 9 · F4 — şüpheli etkinlik eşikleri (hafiza/faz9.md). Sınıf özniteliği: testte
    # monkeypatch ile düşürülebilir.
    uyari_yildiz_esik = 10          # 24 saatte ≤1 yıldız sayısı
    uyari_yildiz_kat = 3.0          # ... ve 30 günlük günlük ortalamanın katı
    uyari_sikayet_esik = 3          # 7 günde bir kişinin içeriklerine gelen şikâyet
    uyari_sikayet_gun = 7
    uyari_ip_esik = 3               # 24 saatte aynı IP özetinden kayıt


# Servis içinde: from services.auth.config import settings
settings = AuthConfig()
