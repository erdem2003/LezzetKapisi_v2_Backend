"""
NLP servisi — Türkçe yorumları BERT ile çok-etiketli sınıflandırır (eski CommentClassification'ın
v2 karşılığı; aynı model, aynı mantık). YOLO servisi deseninin kardeşi.

  POST /nlp-api/internal/classify   { "text": "..." }  →  { "labels": [int, ...] }
        labels = business_stats.labels[8] / menu_stats ile HİZALI etiket indeksleri.
        Hiçbir etiket eşiği geçemezse [7] (belirsiz) döner.

İÇ UÇ: yalnızca NLP Worker çağırır (gateway dışarı açmaz) → JWT YOK (recompute internal deseni gibi).
DB YOK (stateless). Model açılışta bir kez yüklenir (nlp_model import).

Çalıştırma (proje kökünden):
    python -m uvicorn services.nlp.main:app --port 8007
"""

import logging

from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import BaseModel

from shared.logging_setup import install_request_id, setup_logging

from shared.internal_auth import require_internal_token

from services.nlp.inference import classify
from services.nlp.nlp_model import model

# (log kurulumu setup_logging'de — JSON formatter + tek handler)
log = logging.getLogger("nlp")

# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("nlp")

app = FastAPI(title="NLP Comment Classification Service")
install_request_id(app, "nlp")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# nlp:8000/metrics'e sorar. NLP zaten dışarı hiç açılmıyor (yalnız NLP Worker
# çağırır) — bu ek internal_token korumalı `router`a DEĞİL app'e bağlı, çünkü
# Prometheus'un internal token göndermesini beklemek gereksiz bir bağımlılık olurdu.
Instrumentator().instrument(app).expose(app, include_in_schema=False)

# NLP servisinin dışa açık HİÇBİR ucu yok — yalnızca NLP Worker çağırır.
# Bu yüzden koruma router seviyesinde (health/ready app'te, onlar hariç).
router = APIRouter(
    prefix="/nlp-api",
    tags=["nlp"],
    dependencies=[Depends(require_internal_token)],
)


class TextRequest(BaseModel):
    text: str


@app.get("/health")
async def health():
    """Liveness: süreç ayakta mı? (modele bakmaz)."""
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    """Readiness: model yüklendi mi? K8s trafik göndermeden önce sorar."""
    if model is not None:
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not ready"})


@router.post("/internal/classify")
async def classify_comment(request: TextRequest):
    """Yorum metnini sınıflandırır → etiket indeksleri. İç uç (JWT yok); NLP Worker çağırır."""
    labels = classify(request.text)
    log.info("cls %s | %s", labels, request.text[:60])
    return {"labels": labels}


app.include_router(router)
