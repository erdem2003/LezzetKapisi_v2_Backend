"""
Test raporu #5 — "yorumu cümleciklere bölüp etiketleri birleştir" yöntemini mevcut (tüm metin)
yöntemle AYNI bağımsız test kümesinde karşılaştırır. Üretime almadan önce ölçmek için.

Çalıştırma (model ve torch nlp konteynerinde):
    docker cp scripts/bert_bolme_karsilastir.py lezzet-nlp:/app/bert_bolme_karsilastir.py
    docker cp tests/olcum/bert_test_kumesi.jsonl lezzet-nlp:/app/bert_test_kumesi.jsonl
    docker exec -w /app lezzet-nlp python bert_bolme_karsilastir.py bert_test_kumesi.jsonl
"""

import json
import os
import re
import sys

from services.nlp.inference import _THRESHOLD, predict_probs
from services.nlp.labels import LABELS

BELIRSIZ = LABELS.index("belirsiz")
PARCA_ESIK = float(os.getenv("PARCA_ESIK", str(_THRESHOLD)))
AYIRICI = re.compile(r"[.,;!?]+|\s(?:ve|ama|fakat|ancak|ayrıca)\s", re.IGNORECASE)


def etiketle(p):
    s = {i for i, v in enumerate(p) if v > _THRESHOLD}
    return s or {BELIRSIZ}


def bolunmus(metin):
    """Tüm metnin etiketleri ∪ her cümleciğin (en az 2 kelime) etiketleri; belirsiz yalnız hiçbiri yoksa."""
    etiket = etiketle(predict_probs(metin)) - {BELIRSIZ}
    for parca in AYIRICI.split(metin):
        parca = parca.strip()
        if len(parca.split()) >= 2:
            etiket |= {i for i, v in enumerate(predict_probs(parca)) if v > PARCA_ESIK} - {BELIRSIZ}
    return etiket or {BELIRSIZ}


def olc(ornekler, tahminler):
    tp = fp = fn = tam = 0
    for o, t in zip(ornekler, tahminler):
        g = {LABELS.index(e) for e in o["etiketler"]}
        tp += len(g & t); fp += len(t - g); fn += len(g - t); tam += g == t
    p = tp / (tp + fp) if tp + fp else 0
    r = tp / (tp + fn) if tp + fn else 0
    f = 2 * p * r / (p + r) if p + r else 0
    return {"precision": round(p, 3), "recall": round(r, 3), "mikro_f1": round(f, 3),
            "tam_isabet": f"{tam}/{len(ornekler)}"}


ornekler = [json.loads(s) for s in open(sys.argv[1], encoding="utf-8") if s.strip()]
tum = [etiketle(predict_probs(o["metin"])) for o in ornekler]
bol = [bolunmus(o["metin"]) for o in ornekler]
print(json.dumps({"esik": _THRESHOLD, "parca_esik": PARCA_ESIK, "tum_metin": olc(ornekler, tum), "bolunmus": olc(ornekler, bol)},
                 ensure_ascii=False))
coklu = [(o, t, b) for o, t, b in zip(ornekler, tum, bol) if len(o["etiketler"]) > 1]
print(f"cok-etiketli ornek: {len(coklu)}")
for o, t, b in zip(ornekler, tum, bol):
    if t != b:
        g = {LABELS.index(e) for e in o["etiketler"]}
        print(f"  gercek={sorted(g)} tum={sorted(t)} bolunmus={sorted(b)} :: {o['metin'][:70]}")
