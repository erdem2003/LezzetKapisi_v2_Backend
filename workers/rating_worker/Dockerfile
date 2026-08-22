# syntax=docker/dockerfile:1
#
# Rating Worker imajı — stream:star + stream:price'ı tüketir, ortalamaları
# ilgili servise yeniden hesaplatır.
#
#     docker build -f workers/rating_worker/Dockerfile -t lezzet-rating-worker .
#     (bağlam: proje kökü)
#
# Worker imajlarının servis imajlarından farkı için workers/mail_worker/Dockerfile'a bakın.

FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY workers/rating_worker/requirements.txt ./requirements-svc.txt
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
COPY workers/rating_worker/ ./workers/rating_worker/
USER appuser
CMD ["python", "-m", "workers.rating_worker.worker"]
