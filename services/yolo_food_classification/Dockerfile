# syntax=docker/dockerfile:1
#
# Food Classification Service imajı — YOLO ile fotoğraftan yemek kategorisi.
#
#     docker build -f services/yolo_food_classification/Dockerfile -t lezzet-yolo .
#     (bağlam: proje kökü)
#
# NLP imajıyla aynı iki karar geçerli:
#   - torch CPU sürümünden kurulur (CUDA paketleri ~2.5 GB, GPU yok)
#   - model ağırlığı (best.pt, 50 MB) imaja gömülür
#
# EK OLARAK: ultralytics/opencv, sistem kütüphanelerine ihtiyaç duyar.
# `opencv-python-headless` GUI bağımlılıklarını (libGL vb.) elese de libglib
# hâlâ gerekir; slim imajda o bile yok, bu yüzden elle kuruyoruz.

# ---- 1) builder -----------------------------------------------------------
FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app

RUN pip install --index-url https://download.pytorch.org/whl/cpu \
        torch==2.8.0 torchvision==0.23.0

COPY requirements.txt ./requirements-shared.txt
COPY services/yolo_food_classification/requirements.txt ./requirements-svc.txt
RUN pip install -r requirements-shared.txt -r requirements-svc.txt

# ⚠️ ultralytics, requirements'ta SABİTLENMİŞ olan opencv-python-headless'ın ÜSTÜNE
# kendi bağımlılığı olan GUI'li `opencv-python`u da kuruyor. İkisi aynı `cv2` paketine
# yazdığı için `import cv2` GUI sürümünü buluyor ve konteynerde olmayan X kütüphanelerini
# (libxcb.so.1 ...) arayıp patlıyor:
#     ImportError: libxcb.so.1: cannot open shared object file
#
# İki çözüm vardı: (a) eksik X kütüphanelerini apt ile kurmak, (b) GUI sürümünü etkisizleştirmek.
# (b) seçildi: sunucuda ekran YOK, GUI opencv ölü ağırlık.
#
# `pip uninstall` DENENDİ ve terk edildi: iki paket AYNI `cv2/` dizinini paylaşıyor,
# uninstall o dizini yedeklemek için taşımaya çalışıyor ve büyük katmanda I/O hatası
# verebiliyor. Bunun yerine headless sürüm `--force-reinstall --no-deps` ile ÜSTÜNE
# yazılıyor: `cv2` ikilikleri headless olanlarla değişiyor, X kütüphanesi aranmıyor,
# ultralytics'in bağımlılık ağacına da dokunulmuyor.
RUN pip install --no-cache-dir --force-reinstall --no-deps opencv-python-headless==4.13.0.92


# ---- 2) runtime -----------------------------------------------------------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH" \
    YOLO_CONFIG_DIR=/tmp/ultralytics

# opencv/ultralytics'in çalışma zamanı sistem bağımlılığı.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY shared/ ./shared/
COPY services/yolo_food_classification/ ./services/yolo_food_classification/
USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=4).status==200 else 1)"

CMD ["uvicorn", "services.yolo_food_classification.main:app", "--host", "0.0.0.0", "--port", "8000"]
