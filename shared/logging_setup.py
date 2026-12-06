"""
Yapılandırılmış log (JSON) + istek kimliği (request-id) — tüm servis ve worker'ların ortak tuğlası.

NEDEN (F4):
  1. GKE'nin log toplayıcısı (Cloud Logging) satırı JSON olarak verirsen ALANLARINI ayırır;
     düz metin verirsen tek bir string olarak saklar ve aranamaz hale gelir.
  2. Bir istek gateway'den geçip 3 servise ve oradan worker'a dağılıyor. Aralarındaki bağı
     kuran tek şey ORTAK BİR KİMLİK. NGINX zaten `X-Request-Id` üretiyor (gateway/nginx.conf);
     eksik olan, servislerin onu okuyup her log satırına basması ve İLERİ TAŞIMASI.

ZİNCİR (bir isteğin izlenebildiği yol):
    NGINX  --X-Request-Id-->  Servis  --X-Request-Id-->  başka servisin internal ucu
                                 |
                                 +--(event alanı: request_id)--> Kuyruk --> Worker --> internal uç

  Yani: HTTP tarafında BAŞLIK, kuyruk tarafında EVENT ALANI taşır. İkisi de aynı değeri
  `contextvars` üzerinden okur, bu yüzden kodun geri kalanı request_id'yi hiç görmez.

NEDEN contextvars:
  asyncio'da aynı süreçte onlarca istek iç içe koşar; global bir değişken karışırdı.
  ContextVar her görev (task) için ayrı değer tutar — thread-local'in async karşılığı.

KULLANIM:
  Servis:  setup_logging("business"); install_request_id(app)      # main.py
  Worker:  setup_logging("rating-worker")                          # worker.py
           with request_id_scope(fields.get("request_id")): ...    # her iş için
"""

import json
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

HEADER_NAME = "X-Request-Id"

# İstek kimliği — her async görev için ayrı. Yoksa "-" (log satırı yine geçerli JSON).
_request_id: ContextVar[str] = ContextVar("request_id", default="-")

# JSON'a olduğu gibi kopyalanmaması gereken LogRecord alanları (kalanı "extra" sayılır).
_STANDART_ALANLAR = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()
) | {"message", "asctime", "taskName"}


def get_request_id() -> str:
    """O an işlenen isteğin/işin kimliği. Yoksa '-'."""
    return _request_id.get()


def set_request_id(value: "str | None") -> str:
    """Kimliği ayarlar (boşsa yeni üretir) ve kullanılan değeri döner."""
    rid = (value or "").strip() or uuid.uuid4().hex
    _request_id.set(rid)
    return rid


@contextmanager
def request_id_scope(value: "str | None"):
    """Bir blok boyunca kimliği ayarlar, çıkışta ESKİ değeri geri koyar.

    Worker döngüsünde kullanılır: her iş kendi kimliğiyle loglanır, iş bitince
    sonraki işe sızmaz.
    """
    token = _request_id.set((value or "").strip() or uuid.uuid4().hex)
    try:
        yield _request_id.get()
    finally:
        _request_id.reset(token)


class JsonFormatter(logging.Formatter):
    """Her log satırını tek satırlık JSON'a çevirir.

    ensure_ascii=False: Türkçe karakterler `\\u011f` gibi kaçışlarla değil, olduğu gibi
    yazılır. (Windows konsolunda cp1254 sorunu çıkarmasın diye stdout satır satır
    yazılırken hata YUTULMAZ; sorun yaşanırsa PYTHONIOENCODING=utf-8 verilir — Dockerfile'da var.)
    """

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        kayit = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
                  + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "request_id": get_request_id(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            kayit["exc"] = self.formatException(record.exc_info)

        # logger.info("...", extra={"business_id": ...}) ile eklenen alanlar da JSON'a girsin.
        for k, v in record.__dict__.items():
            if k not in _STANDART_ALANLAR and not k.startswith("_"):
                kayit[k] = v if isinstance(v, (str, int, float, bool, type(None))) else str(v)

        return json.dumps(kayit, ensure_ascii=False)


_KURULU = False   # setup_logging bir kez kurar; bkz. fonksiyon içindeki not.


def setup_logging(service: str, level: "str | None" = None) -> None:
    """Kök logger'ı JSON formatına alır (stdout).

    Konteynerde log dosyaya değil STDOUT'a yazılır; toplayıcı (Docker/K8s) oradan alır.
    Var olan handler'lar temizlenir — uvicorn kendi handler'ını kurmuş olabilir; iki
    handler kalırsa her satır iki kez basılır.
    """
    # İLK KURULUM KAZANIR. Gömülü worker modunda (shared/embedded_workers.py) worker
    # modülü import edilirken kendi setup_logging("rating-worker") çağrısını yapar ve
    # süreç ZATEN business servisi olduğu hâlde tüm logların "service" alanını
    # "rating-worker" yazardı — HTTP erişim logları dahil. Süreci kim açtıysa ad onun.
    # Worker'ın kimliği zaten her satırdaki "logger" alanında duruyor.
    global _KURULU
    if _KURULU:
        logging.getLogger(__name__).debug(
            "setup_logging tekrar cagrildi, ilk ad korunuyor: istenen=%s", service
        )
        return
    _KURULU = True

    seviye = (level or os.getenv("LOG_LEVEL", "INFO")).upper()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))

    root = logging.getLogger()
    for eski in list(root.handlers):
        root.removeHandler(eski)
    root.addHandler(handler)
    root.setLevel(seviye)

    # uvicorn kendi logger'larına handler takar (propagate=False) → JSON'a uymazlar.
    # Handler'larını alıp köke bağlıyoruz ki erişim logu da JSON olsun.
    for ad in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(ad)
        lg.handlers = []
        lg.propagate = True
    erisim = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _SorguDizesiniSil) for f in erisim.filters):
        erisim.addFilter(_SorguDizesiniSil())


class _SorguDizesiniSil(logging.Filter):
    """uvicorn erişim logundan ?sorgu dizesini çıkarır (KVKK, test raporu 2026-11-24).

    "Yakınımdaki" uçları konumu sorguda taşıyor (?lat=..&lng=..); uvicorn tam yolu yazdığı
    için her arama kullanıcının koordinatını loga düşürüyordu. uvicorn.access kaydının
    argümanları: (istemci, metot, tam_yol, http_sürümü, durum) — üçüncüsünü kırpıyoruz.
    Kendi "http" erişim logumuz (RequestIdMiddleware) zaten yalnız scope["path"] yazar."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "?" in args[2]:
            record.args = args[:2] + (args[2].split("?", 1)[0],) + args[3:]
        return True


class RequestIdMiddleware:
    """Saf ASGI middleware: gelen X-Request-Id'yi context'e koyar, yanıta geri basar.

    BaseHTTPMiddleware yerine saf ASGI: araya ek bir task/anyio akışı sokmaz, bu yüzden
    contextvar aynı görevde kalır (BaseHTTPMiddleware'de contextvar sızıntısı bilinen bir
    tuzaktır) ve stream'li yanıtları (media upload) bozmaz.
    """

    def __init__(self, app, service: str = "") -> None:
        self.app = app
        self.service = service
        self.log = logging.getLogger("http")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        gelen = None
        for ad, deger in scope.get("headers", []):
            if ad == b"x-request-id":
                gelen = deger.decode("latin-1")
                break

        with request_id_scope(gelen) as rid:
            basladi = time.perf_counter()
            durum = {"code": 0}

            async def send_wrapper(message):
                if message["type"] == "http.response.start":
                    durum["code"] = message["status"]
                    message.setdefault("headers", [])
                    message["headers"].append((b"x-request-id", rid.encode("latin-1")))
                await send(message)

            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                # Erişim logu: yol + durum + süre. request_id JSON'a formatter tarafından eklenir.
                self.log.info(
                    "%s %s -> %s",
                    scope.get("method", "-"),
                    scope.get("path", "-"),
                    durum["code"] or 500,
                    extra={
                        "http_method": scope.get("method", "-"),
                        "path": scope.get("path", "-"),
                        "status": durum["code"] or 500,
                        "duration_ms": round((time.perf_counter() - basladi) * 1000, 1),
                    },
                )


def install_request_id(app, service: str = "") -> None:
    """FastAPI uygulamasına request-id middleware'ini takar (main.py'de tek satır)."""
    app.add_middleware(RequestIdMiddleware, service=service)
    # Yanıt dili (Accept-Language): dili ayarlar, İngilizce isteklerde mesajları çevirir.
    from shared.dil import DilMiddleware
    app.add_middleware(DilMiddleware)


def trace_headers() -> dict[str, str]:
    """Servisler-arası HTTP çağrılarına eklenecek izleme başlığı.

    internal_headers() ile birleştirilir: `{**internal_headers(), **trace_headers()}`.
    Böylece bir isteğin kimliği servis sınırını geçerken kaybolmaz.
    """
    rid = get_request_id()
    return {HEADER_NAME: rid} if rid and rid != "-" else {}
