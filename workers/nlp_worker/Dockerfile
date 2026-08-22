# syntax=docker/dockerfile:1
#
# NLP Worker imajı — stream:comment'i tüketir.
#
#     docker build -f workers/nlp_worker/Dockerfile -t lezzet-nlp-worker .
#     (bağlam: proje kökü)
#
# DİKKAT: Bu imajda torch/transformers YOKTUR ve olmamalıdır. Worker modeli
# kendisi çalıştırmaz; metni HTTP ile NLP SERVİSİNE gönderip sonucu alır.
# Ağır kütüphaneler tek bir yerde (nlp servisi) durur → bu imaj birkaç GB yerine
# birkaç on MB kalır ve bağımsız ölçeklenir.
#
# Worker imajlarının servis imajlarından farkı için workers/mail_worker/Dockerfile'a bakın.

FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY workers/nlp_worker/requirements.txt ./requirements-svc.txt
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
COPY workers/nlp_worker/ ./workers/nlp_worker/
USER appuser
CMD ["python", "-m", "workers.nlp_worker.worker"]
