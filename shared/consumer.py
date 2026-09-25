"""
Ortak stream tüketicisi — üç worker'ın (mail, rating, nlp) paylaştığı döngü.

NEDEN BURADA:
  Üç worker'da da BİREBİR aynı ~50 satır vardı (XGROUP CREATE / XAUTOCLAIM /
  XREADGROUP / XACK). DLQ'yu (C3) üç ayrı yere yazmak yerine tek yere yazıyoruz;
  worker'larda yalnızca "bu işi nasıl yaparım" (handler) kalıyor.

DÖNGÜ (tick):
  a) XAUTOCLAIM → belirli süredir askıda kalan (çökmüş worker'dan kalan) işleri devral
  b) XREADGROUP → yeni işleri oku (block_ms kadar blokla)
  c) Her iş: handler → başarı XACK
                     → hata + deneme < MAX  → ACK ETME (pending kalır, sonra tekrar)
                     → hata + deneme >= MAX → DLQ'ya taşı + XACK

HANDLER SÖZLEŞMESİ (worker'ın uyması gereken tek kural):
  - İş başarılıysa    → sessizce dön (ACK edilir)
  - KALICI sorun ise  → log'la ve sessizce dön (ACK edilir; tekrar denemek düzeltmez)
                        örn. bilinmeyen iş türü, eksik alan, silinmiş kayıt
  - GEÇİCİ sorun ise  → exception fırlat (SMTP kapalı, servis down) → tekrar denenir

TESLİM SAYACI NEREDEN GELİYOR:
  Bizim kodumuz sayaç tutmaz. Redis her consumer group için PEL (Pending Entries List)
  tutar; bir mesaj her teslim edildiğinde (XREADGROUP veya XAUTOCLAIM) sayaç artar.
  XPENDING ile okunur (`times_delivered`). Yani worker yeniden başlasa, replikalar
  değişse bile sayaç doğru kalır — durum Redis'te.

TESLİM GARANTİSİ: at-least-once. İş idempotent olmalı.
"""

import logging
import time
from typing import Callable, Iterable

import redis
from redis.exceptions import ResponseError

from shared.event_bus import STREAM_MAXLEN, dlq_name
from shared.logging_setup import request_id_scope

BLOCK_MS = 5_000          # yeni iş yoksa en fazla bu kadar blokla
IDLE_RETRY_MS = 60_000    # bu kadar süredir askıda kalan pending iş devralınır
BATCH = 10                # tek turda alınacak en fazla mesaj
MAX_DENEME = 5            # bu kadar başarısız denemeden sonra iş DLQ'ya taşınır



GIZLI_ANAHTARLAR = ("code", "password", "token", "secret")


def maskele(alanlar: dict) -> dict:
    """Log/DLQ için kopya: anahtarında sır geçen değerler '***'."""
    return {k: ("***" if any(g in str(k).lower() for g in GIZLI_ANAHTARLAR) else v)
            for k, v in alanlar.items()}

class StreamConsumer:
    """Bir consumer group ile bir veya birkaç stream'i tüketir.

    Kullanım:
        StreamConsumer(
            redis_url=settings.redis_queue_url,
            streams=STREAM_MAIL,          # tek stream ya da (a, b) demeti
            group="cg-mail",
            consumer=f"mail-worker-{socket.gethostname()}",
            handler=handle,
            log=log,
        ).run()
    """

    def __init__(
        self,
        *,
        streams: "str | Iterable[str]",
        group: str,
        consumer: str,
        handler: Callable[[dict], None],
        redis_url: "str | None" = None,
        client: "redis.Redis | None" = None,
        log: "logging.Logger | None" = None,
        block_ms: int = BLOCK_MS,
        idle_retry_ms: int = IDLE_RETRY_MS,
        batch: int = BATCH,
        max_deneme: int = MAX_DENEME,
    ) -> None:
        if client is None:
            if not redis_url:
                raise ValueError("redis_url veya client verilmeli")
            client = redis.from_url(redis_url, decode_responses=True)

        self.r = client
        self.streams = (streams,) if isinstance(streams, str) else tuple(streams)
        self.group = group
        self.consumer = consumer
        self.handler = handler
        self.log = log or logging.getLogger(consumer)
        self.block_ms = block_ms
        self.idle_retry_ms = idle_retry_ms
        self.batch = batch
        self.max_deneme = max_deneme

    # -- kurulum ------------------------------------------------------------
    def ensure_groups(self) -> None:
        """Her stream için consumer group'u oluşturur (yoksa).

        id="0" → grup, stream'de ZATEN BİRİKMİŞ işleri de görür (id="$" olsaydı
        yalnızca bundan sonrakileri görürdü ve worker ilk kez açılırken bekleyen
        işler sonsuza kadar işlenmezdi).
        mkstream=True → stream henüz yoksa boş olarak yaratılır.
        """
        for stream in self.streams:
            try:
                self.r.xgroup_create(stream, self.group, id="0", mkstream=True)
                self.log.info("Consumer group olusturuldu: %s @ %s", self.group, stream)
            except ResponseError as e:
                if "BUSYGROUP" not in str(e):   # zaten varsa sorun değil
                    raise

    # -- DLQ ----------------------------------------------------------------
    def _teslim_sayisi(self, stream: str, msg_id: str) -> int:
        """Mesaj bu gruba kaç kez teslim edildi (XPENDING → times_delivered).

        Sayaç bizde değil Redis'te: her XREADGROUP/XAUTOCLAIM teslimi artırır.
        Mesaj PEL'de yoksa (başkası ACK'lemiş) 0 döner → DLQ'ya taşınmaz.
        """
        try:
            kayitlar = self.r.xpending_range(
                stream, self.group, min=msg_id, max=msg_id, count=1
            )
        except ResponseError as e:
            self.log.error("xpending hatasi stream=%s id=%s: %s", stream, msg_id, e)
            return 0
        return int(kayitlar[0]["times_delivered"]) if kayitlar else 0

    def _dlq_ya_tasi(
        self, stream: str, msg_id: str, fields: dict, hata: Exception, sayac: int
    ) -> None:
        """İşi DLQ stream'ine kopyalar, sonra ana kuyruktan ACK'ler.

        SIRA ÖNEMLİ: önce XADD, sonra XACK. Ters olsaydı XADD patladığında iş
        hem ana kuyruktan düşmüş hem DLQ'ya girmemiş olur, yani KAYBOLURDU.
        XADD patlarsa ACK etmiyoruz → iş pending kalır, sonraki turda yeniden
        denenir (Redis toparlanınca DLQ'ya gider).

        Orijinal alanlar aynen taşınır; üstüne teşhis için dlq_* alanları eklenir.
        """
        # Doğrulama kodu gibi sırlar DLQ'ya ve ERROR loguna DÜZ METİN yazılmaz (güvenlik
        # denetimi 2026-09-25): log/DLQ okuyabilen biri kodla hesap doğrulayabiliyordu.
        # Kod 10 dk'da zaten geçersiz; DLQ'dan yeniden oynatmanın anlamı yok.
        kayit = maskele(fields)
        kayit["dlq_stream"] = stream
        kayit["dlq_msg_id"] = msg_id
        kayit["dlq_group"] = self.group
        kayit["dlq_deneme"] = str(sayac)
        kayit["dlq_hata"] = f"{type(hata).__name__}: {hata}"[:500]
        kayit["dlq_zaman"] = time.strftime("%Y-%m-%d %H:%M:%S")

        hedef = dlq_name(stream)
        try:
            self.r.xadd(hedef, kayit, maxlen=STREAM_MAXLEN, approximate=True)
            self.r.xack(stream, self.group, msg_id)
        except Exception as e:
            self.log.error(
                "DLQ'ya tasinamadi (pending kalacak) %s id=%s: %s", stream, msg_id, e
            )
            return

        # Bu satır C3'ün asıl amacı: kalıcı hata SESSİZ kalmasın.
        self.log.error(
            "DLQ'YA TASINDI (%d deneme basarisiz) %s -> %s id=%s hata=%s alanlar=%s",
            sayac, stream, hedef, msg_id, kayit["dlq_hata"], maskele(fields),
        )

    # -- işleme -------------------------------------------------------------
    def _isle(self, stream: str, msg_id: str, fields: "dict | None") -> None:
        if not fields:
            # XAUTOCLAIM, arada silinmiş (XDEL) mesaj için boş alan döndürebilir:
            # işlenecek bir şey yok, PEL'den düşür.
            self.r.xack(stream, self.group, msg_id)
            return

        # F4 — İZ SÜRME: event'i bırakan istek kimliğini (varsa) bu işin log'larına taşı.
        # Böylece "mobil -> gateway -> business -> kuyruk -> worker -> menu" zinciri tek
        # request_id ile grep'lenebilir. Kapsam bloktan çıkınca eski değere döner.
        with request_id_scope(fields.get("request_id")):
            try:
                self.handler(fields)
                self.r.xack(stream, self.group, msg_id)
                return
            except Exception as e:
                hata = e

            sayac = self._teslim_sayisi(stream, msg_id)
            if sayac >= self.max_deneme:
                self._dlq_ya_tasi(stream, msg_id, fields, hata, sayac)
            else:
                # ACK YOK → mesaj pending kalır → idle_retry_ms sonra XAUTOCLAIM devralır.
                self.log.warning(
                    "Is islenemedi (%d/%d deneme, tekrar denenecek) stream=%s id=%s: %s",
                    sayac, self.max_deneme, stream, msg_id, hata,
                )

    def tick(self) -> None:
        """Döngünün tek turu. Testler bunu doğrudan çağırabilsin diye ayrı."""
        # a) askıda kalan işleri devral (çökmüş worker'ın işi kaybolmasın)
        for stream in self.streams:
            try:
                _next, claimed, _deleted = self.r.xautoclaim(
                    stream, self.group, self.consumer,
                    min_idle_time=self.idle_retry_ms, start_id="0-0", count=self.batch,
                )
            except ResponseError as e:
                self.log.error("xautoclaim hatasi (%s): %s", stream, e)
                continue
            for msg_id, fields in claimed:
                self._isle(stream, msg_id, fields)

        # b) yeni işleri oku (bloklayarak — boşta CPU yakmaz)
        resp = self.r.xreadgroup(
            self.group, self.consumer,
            {s: ">" for s in self.streams}, count=self.batch, block=self.block_ms,
        )
        for stream, messages in resp or []:
            for msg_id, fields in messages:
                self._isle(stream, msg_id, fields)

    def run(self) -> None:
        self.ensure_groups()
        self.log.info(
            "Worker basladi. consumer=%s streams=%s grup=%s max_deneme=%d",
            self.consumer, ",".join(self.streams), self.group, self.max_deneme,
        )
        while True:
            self.tick()
