# syntax=docker/dockerfile:1
#
# Chatbot Service imajı — LangGraph agent + RAG (Chroma) + Whisper.
#
#     docker build -f services/chatbot/Dockerfile -t lezzet-chatbot .   (bağlam: proje kökü)
#
# DİĞER SERVİS İMAJLARINDAN İKİ FARKI:
#
# 1) CHROMA KLASÖRÜ İMAJA GİRMEZ.
#    Vektör deposu ÜRETİLEN veridir (rag/build.py yazar), kaynak kod değil.
#    .dockerignore'da `chroma` var; klasör çalışma anında mount edilir
#    (compose: ./services/chatbot/chroma → /app/chroma; K8s: PVC).
#    Gömseydik her yeniden indeksleme imaj yeniden derlemesi gerektirirdi.
#
# 2) VERİTABANINA HİÇ BAĞLANMAZ (F4, mimari denetim düzeltmesi).
#    Eskiden chatbot_ro salt-okunur rolüyle menu_db/business_db'ye doğrudan SQL
#    atıyordu (database-per-service ihlali); artık business/menu servislerinin
#    internal HTTP uçlarını çağırıyor (services/chatbot/db.py, httpx.AsyncClient).
#    chatbot_ro rolü Postgres'ten DROP edildi — imajda DB bağlantı bilgisi yok.
#
# NOT: torch YOK. Chatbot modeli kendi çalıştırmaz, OpenAI'ye HTTP atar →
# imaj NLP/YOLO'nun aksine küçüktür.

# ---- 1) builder: bağımlılıkları bir venv'e kur -----------------------------
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app
COPY requirements.txt ./requirements-shared.txt
COPY services/chatbot/requirements.txt ./requirements-svc.txt
RUN pip install -r requirements-shared.txt -r requirements-svc.txt


# ---- 2) runtime: sadece venv + kaynak kod ---------------------------------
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
COPY services/chatbot/ ./services/chatbot/

# Mount edilmezse de var olsun (boş RAG = servis ayakta, sohbet çalışır, RAG boş döner).
RUN mkdir -p /app/chroma && chown appuser:appuser /app/chroma

# Acilis betigi: depo yoksa kurar, sonra uvicorn'a devreder (bkz. betigin basligi).
COPY services/chatbot/docker-entrypoint.sh /usr/local/bin/chatbot-entrypoint.sh
RUN chmod +x /usr/local/bin/chatbot-entrypoint.sh

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4).status==200 else 1)"

CMD ["/usr/local/bin/chatbot-entrypoint.sh"]
