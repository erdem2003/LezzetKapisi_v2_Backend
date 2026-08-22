# syntax=docker/dockerfile:1
#
# Media Service imajı (GCS'e foto yükleme).  Build bağlamı proje KÖKÜDÜR:
#     docker build -f services/media/Dockerfile -t lezzet-media .
#
# GCS KİMLİĞİ İMAJA GİRMEZ. Yerelde `GOOGLE_APPLICATION_CREDENTIALS` ile bir
# service-account dosyası MOUNT edilir; GKE'de Workload Identity kullanılır
# (anahtar dosyası hiç olmaz). Bu yüzden .dockerignore *credentials*.json'ı eler.
#
# Aşamaların ayrıntılı açıklaması için services/auth/Dockerfile'a bakın.

FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY services/media/requirements.txt ./requirements-svc.txt
RUN pip install -r requirements-shared.txt -r requirements-svc.txt


FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH"
RUN useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY shared/ ./shared/
COPY services/media/ ./services/media/
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2).status==200 else 1)"
CMD ["uvicorn", "services.media.main:app", "--host", "0.0.0.0", "--port", "8000"]
