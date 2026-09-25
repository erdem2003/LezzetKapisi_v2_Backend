# syntax=docker/dockerfile:1
#
# Audit Worker imajı — stream:audit'i tüketir, admin kararlarını auth_db'ye yazdırır.
#
#     docker build -f workers/audit_worker/Dockerfile -t lezzet-audit-worker .
#     (bağlam: proje kökü)
#
# SERVİS İMAJLARINDAN FARKI: worker HTTP sunucusu değildir.
#   - EXPOSE yok (port dinlemiyor)
#   - HEALTHCHECK yok (yoklanacak uç yok; canlılık, sürecin ayakta olmasıdır.
#     K8s'te kuyruk derinliğine göre HPA ile ölçeklenir.)
#   - CMD uvicorn değil, doğrudan tüketici döngüsü
#

FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY workers/audit_worker/requirements.txt ./requirements-svc.txt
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
COPY workers/audit_worker/ ./workers/audit_worker/
USER appuser
CMD ["python", "-m", "workers.audit_worker.worker"]
