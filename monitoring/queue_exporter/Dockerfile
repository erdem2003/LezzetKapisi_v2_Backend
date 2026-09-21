# syntax=docker/dockerfile:1
#
# Kuyruk derinligi exporter imaji (#41) — Prometheus'un XLEN stream:* degerini
# okuyabilmesi icin kucuk bir /metrics ucu sunar.
#
# ONEMLI — build BAGLAMI proje KOKUDUR (bu klasor degil):
#     docker build -f monitoring/queue_exporter/Dockerfile -t lezzet-queue-exporter .
# Sebep: imajin shared/event_bus.py'ye ihtiyaci var (STREAM_* sabitleri icin,
# stream adlari iki yerde ayri ayri yazilmasin diye).
#
# Diger 11 imajla AYNI desen: iki asamali, non-root (Kural 6).

# ---- 1) builder: bagimliliklari bir venv'e kur -----------------------------
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app
COPY monitoring/queue_exporter/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt


# ---- 2) runtime: sadece venv + kaynak kod ---------------------------------
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH"

# ROOT OLMAYAN kullanici: konteyner ele gecirilse bile root yetkisi olmasin.
RUN useradd --create-home --uid 10001 appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY shared/ ./shared/
COPY monitoring/queue_exporter/ ./monitoring/queue_exporter/

USER appuser

EXPOSE 9200

# curl yok (slim imaj) -> saglik kontrolu Python ile; /metrics zaten var olan ucumuz.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:9200/metrics',timeout=2).status==200 else 1)"

CMD ["python", "monitoring/queue_exporter/main.py"]
