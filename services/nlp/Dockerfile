# syntax=docker/dockerfile:1
#
# NLP Service imajı — Türkçe BERT ile yorum sınıflandırma.
#
#     docker build -f services/nlp/Dockerfile -t lezzet-nlp .   (bağlam: proje kökü)
#
# BU İMAJ DİĞERLERİNDEN ÜÇ NOKTADA AYRILIR:
#
# 1) TORCH'UN CPU SÜRÜMÜ.
#    `pip install torch` Linux'ta varsayılan olarak CUDA kütüphanelerini de çeker
#    (~2.5 GB, NVIDIA sürücüleri için). Sunucuda GPU yok → hepsi ölü ağırlık.
#    PyTorch'un CPU indeksinden kurunca imaj birkaç GB küçülür.
#
# 2) MODEL AĞIRLIĞI İMAJA GÖMÜLÜR (best_model.pt, 423 MB).
#    Alternatifi açılışta GCS'ten indirmekti; gömmeyi seçtik çünkü pod açılışı
#    ağa bağlı olmuyor, ekstra kimlik/bucket kurulumu gerekmiyor. İmaj büyük ama
#    node imajı bir kez çekip önbelleğe alır. (İmaj boyutu sorun olursa init
#    container ile indirmeye geçmek küçük bir değişiklik.)
#
# 3) HUGGINGFACE TABAN MODELİ BUILD SIRASINDA İNDİRİLİR.
#    Kod `from_pretrained("dbmdz/bert-base-turkish-cased")` çağırıyor; bu, ilk
#    çalıştırmada internetten ~450 MB indirir. Konteynerde bu KABUL EDİLEMEZ:
#    her pod açılışı yavaşlar ve HuggingFace erişilemezse servis hiç kalkmaz.
#    Build'de indirip imaja koyuyoruz → çalışma zamanında internet gerekmez.

# ---- 1) builder -----------------------------------------------------------
FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app

# Önce torch'un CPU sürümü; sonra kalan paketler (torch zaten kurulu sayılır).
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.8"

COPY requirements.txt ./requirements-shared.txt
COPY services/nlp/requirements.txt ./requirements-svc.txt
RUN pip install -r requirements-shared.txt -r requirements-svc.txt

# Taban BERT modelini ve tokenizer'ı şimdiden indir (bkz. yukarıdaki 3. madde).
ENV HF_HOME=/opt/hf
RUN python -c "\
from transformers import BertModel, BertTokenizer; \
BertModel.from_pretrained('dbmdz/bert-base-turkish-cased'); \
BertTokenizer.from_pretrained('dbmdz/bert-base-turkish-cased')"


# ---- 2) runtime -----------------------------------------------------------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH" \
    HF_HOME=/opt/hf \
    HF_HUB_OFFLINE=1

RUN useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/hf /opt/hf
COPY shared/ ./shared/
COPY services/nlp/ ./services/nlp/
USER appuser
EXPOSE 8000

# Model belleğe yüklenene kadar sağlık kontrolü beklemeli: start-period UZUN.
# /ready modelin gerçekten hazır olduğunu söyler (/health yalnızca süreç ayakta mı).
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=4).status==200 else 1)"

CMD ["uvicorn", "services.nlp.main:app", "--host", "0.0.0.0", "--port", "8000"]
