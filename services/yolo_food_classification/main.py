"""
YOLO Food Classification servisi — yemek fotoğrafını sınıflandırır (eski projedeki
FoodClassificationAPI'nin v2 karşılığı; aynı model, aynı mantık).

  POST /food-classification/detect_category  (multipart: file)
        → { "cls": [food_id, ...], "status": bool }
        cls = food_categories.food_id ile HİZALI (YOLO cls + 1). Yalnızca güveni
        eşiğin üstünde olan tespitler döner; tekrarlar atılır.

Kullanım: Menu servisi bunu İÇ ÇAĞRIYLA kullanacak — menü öğesine foto eklenince
kategoriyi (category_ids) otomatik doldurmak için. DB YOK (stateless). Model açılışta
bir kez yüklenir (yolo_model import).

Çalıştırma (proje kökünden):
    python -m uvicorn services.yolo_food_classification.main:app --reload --port 8004
"""

import logging
import os
from io import BytesIO

from fastapi import APIRouter, Depends, FastAPI, File, UploadFile
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from PIL import Image

from shared.logging_setup import install_request_id, setup_logging

from shared.auth_dep import CurrentUser, get_current_user

from services.yolo_food_classification.yolo_model import model

# (log kurulumu setup_logging'de — JSON formatter + tek handler)
log = logging.getLogger("food-classification")

# Bu güvenin altındaki tespitler elenir (eski projede 0.5 sabitti; artık env ile ayarlanabilir).
CONF_THRESHOLD = float(os.getenv("FOOD_CONF_THRESHOLD", "0.5"))

# --- F4: yapılandırılmış log (JSON) + istek kimliği ---
# setup_logging app YARATILMADAN önce çağrılır: lifespan ve uvicorn logger'ları
# bu andan itibaren aynı JSON formatına yazsın.
setup_logging("food-classification")

app = FastAPI(title="YOLO Food Classification Service")
install_request_id(app, "food-classification")   # gelen X-Request-Id'yi context'e alır, yanıta geri basar

# #41 — /metrics ucu tek satırda eklenir (prometheus-fastapi-instrumentator).
# Gateway bunu dışarı AÇMAZ: prometheus servisi compose ağı içinden doğrudan
# food-classification:8000/metrics'e sorar — health/ready gibi bilinçli olarak dış yüzeyde değil.
Instrumentator().instrument(app).expose(app, include_in_schema=False)

router = APIRouter(prefix="/food-classification", tags=["food-classification"])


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


@router.post("/detect_category")
async def detect_category(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),   # JWT zorunlu (client-facing; suistimalı önler)
):
    """Fotoğraftaki yemek kategorilerini döner. cls = food_categories.food_id (YOLO cls + 1)."""
    try:
        contents = await file.read()
        image = Image.open(BytesIO(contents)).convert("RGB")
    except Exception as e:
        log.error("Görsel okunamadı (%s): %s", file.filename, e)
        return JSONResponse(status_code=400, content={"error": "Geçersiz görsel."})

    # Model çıkarımı (bloklayıcı; şimdilik doğrudan — yük artarsa to_thread'e alınır).
    results = model(image)
    boxes = results[0].boxes

    categories: list[int] = []
    for conf, cls in zip(boxes.conf, boxes.cls):
        if float(conf) > CONF_THRESHOLD:
            categories.append(int(cls) + 1)   # food_id = YOLO cls + 1 (food_categories ile hizalı)

    categories = sorted(set(categories))       # tekrarları at, sırala
    log.info("%s → cls %s", file.filename, categories)
    return {"cls": categories, "status": len(categories) > 0}


app.include_router(router)
