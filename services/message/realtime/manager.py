"""
ConnectionManager — bu SÜREÇTEKİ açık WebSocket bağlantıları.

Tek bir replica'nın hafızasıdır; küme geneli bir "kim çevrimiçi" defteri DEĞİLDİR.
Bunu paylaşmaya çalışmak (Redis'te presence tablosu tutmak) ölçeklemeyi zorlaştırır
ve tutarsızlığa açıktır: bağlantı koptuğunda kaydı silecek kimse kalmayabilir.

Küme geneli teslimat şöyle olur: mesaj DB'ye yazılır → `ws:user:{id}` kanalına
duyurulur → hangi replica o kullanıcıyı tutuyorsa duyuruyu alır ve soketine yazar
(bkz. pubsub.py). Böylece süreçler arasında PAYLAŞILAN DURUM YOK, yalnız haber var.

Bir kullanıcının birden çok bağlantısı olabilir (telefon + tablet); hepsine yazılır.
"""

import asyncio
import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        # user_id (str) -> aynı kullanıcının açık soketleri
        self._baglantilar: dict[str, set[WebSocket]] = defaultdict(set)
        self._kilit = asyncio.Lock()

    # -- yaşam döngüsü -----------------------------------------------------
    async def ekle(self, kimlik: str, ws: WebSocket) -> bool:
        """Bağlantıyı kaydeder. Bu kullanıcının İLK bağlantısıysa True döner —
        çağıran o zaman Redis kanalına abone olur (gereksiz abonelik açılmasın)."""
        async with self._kilit:
            ilk = len(self._baglantilar[kimlik]) == 0
            self._baglantilar[kimlik].add(ws)
            return ilk

    async def cikar(self, kimlik: str, ws: WebSocket) -> bool:
        """Bağlantıyı düşürür. SON bağlantıysa True döner — abonelik kapatılır."""
        async with self._kilit:
            self._baglantilar[kimlik].discard(ws)
            if not self._baglantilar[kimlik]:
                self._baglantilar.pop(kimlik, None)
                return True
            return False

    # -- sorgular ----------------------------------------------------------
    def bagli_mi(self, kimlik: str) -> bool:
        """Bu SÜREÇTE bağlı mı? (Kümede başka replica'da olabilir — bkz. modül başlığı.)"""
        return bool(self._baglantilar.get(kimlik))

    def baglanti_sayisi(self) -> int:
        return sum(len(s) for s in self._baglantilar.values())

    # -- gönderim ----------------------------------------------------------
    async def gonder(self, kimlik: str, veri: dict) -> int:
        """Kullanıcının bu süreçteki tüm soketlerine yazar; yazılan soket sayısını döner.

        Kopmuş soketler sessizce atılır: karşı taraf gitmişse hata fırlatmak
        mesajın kendisini (DB'de duruyor) geçersiz kılmaz."""
        soketler = list(self._baglantilar.get(kimlik, ()))
        basarili = 0
        for ws in soketler:
            try:
                await ws.send_json(veri)
                basarili += 1
            except Exception as e:
                logger.info("Soket yazilamadi, dusuruluyor: %s", e)
                await self.cikar(kimlik, ws)
        return basarili


# Süreç başına tek örnek.
manager = ConnectionManager()
