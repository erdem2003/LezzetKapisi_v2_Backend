# syntax=docker/dockerfile:1
#
# Auth Service imajı.
#
# ÖNEMLİ — build BAĞLAMI proje KÖKÜDÜR (bu klasör değil):
#     docker build -f services/auth/Dockerfile -t lezzet-auth .
# Sebep: imajın hem `shared/`e hem kökteki `requirements.txt`e ihtiyacı var.
#
# İki aşamalı (multi-stage): 1) bağımlılıklar kurulur, 2) yalnızca sonuç kopyalanır.
# Kazanç: pip önbelleği, derleyiciler ve ara dosyalar son imaja girmez.

# ---- 1) builder: bağımlılıkları bir venv'e kur -----------------------------
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Önce SADECE requirements kopyalanır: kaynak kod değişince bu katman
# önbellekten gelir, pip yeniden çalışmaz (build hızlanır).
WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY services/auth/requirements.txt ./requirements-svc.txt
# Gomulu worker modu (Render free: background worker tipi yok) icin ek paketler.
COPY requirements-gomulu.txt ./requirements-gomulu.txt
RUN pip install -r requirements-shared.txt -r requirements-svc.txt -r requirements-gomulu.txt


# ---- 2) runtime: sadece venv + kaynak kod ---------------------------------
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH"

# ROOT OLMAYAN kullanıcı: konteyner ele geçirilse bile root yetkisi olmasın.
RUN useradd --create-home --uid 10001 appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY shared/ ./shared/
COPY services/auth/ ./services/auth/
# Worker kaynaklari: GOMULU_WORKERLAR env'i verilirse ayni surecte calisirlar.
COPY workers/ ./workers/

USER appuser

# Konteyner İÇİNDE herkes 8000 dinler; dışarıdaki port eşlemesi compose/K8s işidir.
EXPOSE 8000

# curl yok (slim imaj) → sağlık kontrolü Python ile.
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2).status==200 else 1)"

CMD ["uvicorn", "services.auth.main:app", "--host", "0.0.0.0", "--port", "8000"]
