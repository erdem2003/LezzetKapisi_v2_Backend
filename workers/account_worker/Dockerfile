# syntax=docker/dockerfile:1
#
# Account Worker imajı — stream:account_deleted'i tüketir (#18, KVKK hesap silme):
# her servisin internal silme ucunu HTTP ile çağırır, veritabanına hiç bağlanmaz.
#
#     docker build -f workers/account_worker/Dockerfile -t lezzet-account-worker .
#     (bağlam: proje kökü)
#
# Worker imajlarının servis imajlarından farkı için workers/mail_worker/Dockerfile'a bakın.

FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY workers/account_worker/requirements.txt ./requirements-svc.txt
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
COPY workers/account_worker/ ./workers/account_worker/
USER appuser
CMD ["python", "-m", "workers.account_worker.worker"]
