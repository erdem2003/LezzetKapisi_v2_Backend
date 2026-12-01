"""
Test raporu #5 (devam) — üç yöntemi İKİ sette karşılaştırır:
  bolmesiz   : yalnız tüm metin (eşik 0.2)
  bolme      : tüm metin ∪ her cümleciğin güçlü (>0.5) etiketleri
  korumali   : bolme, ama genel_olumlu olasılığı yüksek (>OLUMLU_ESIK) cümlecikten ŞİKÂYET etiketi alınmaz

Setler:
  tests/olcum/bert_test_kumesi.jsonl   — 102 bağımsız, elle etiketli (#38)
  tests/olcum/gercek_yorum_kontrol.jsonl — yerel veritabanındaki gerçek yorumlardan, anlamı net
                                           olanlar; etiketleri bu çalışmada elle konuldu (2026-12-01)

Çalıştırma (nlp konteynerinde, /tmp altına kopyalanıp):  python bert_bolme_karsilastir2.py
"""

import json
import os
import re

from services.nlp.inference import _THRESHOLD, predict_probs
from services.nlp.labels import LABELS

OLUMLU = LABELS.index("genel_olumlu")
BELIRSIZ = LABELS.index("belirsiz")
PARCA = 0.5
OLUMLU_ESIK = float(os.getenv("OLUMLU_ESIK", "0.5"))
AYIRICI = re.compile(r"[.,;!?]+|\s(?:ve|ama|fakat|ancak|ayrıca)\s", re.IGNORECASE)


def parcalar(metin):
    return [p.strip() for p in AYIRICI.split(metin) if len(p.split()) >= 2]


def bolmesiz(m):
    return {i for i, p in enumerate(predict_probs(m)) if p > _THRESHOLD}


def bolme(m, koruma=False):
    s = bolmesiz(m)
    pp = parcalar(m)
    if len(pp) > 1:
        for p in pp:
            pr = predict_probs(p)
            yeni = {i for i, v in enumerate(pr) if v > PARCA}
            if koruma and pr[OLUMLU] > OLUMLU_ESIK:
                yeni = {i for i in yeni if i in (OLUMLU, BELIRSIZ)}
            s |= yeni
    return s


def son(s):
    s = set(s) - {BELIRSIZ}
    return s or {BELIRSIZ}


def olc(ornek, f):
    tp = fp = fn = tam = 0
    for o in ornek:
        g = {LABELS.index(e) for e in o["etiketler"]}
        t = son(f(o["metin"]))
        tp += len(g & t); fp += len(t - g); fn += len(g - t); tam += g == t
    p = tp / (tp + fp) if tp + fp else 0
    r = tp / (tp + fn) if tp + fn else 0
    return f"P {p:.3f} R {r:.3f} F1 {2*p*r/(p+r) if p+r else 0:.3f} tam {tam}/{len(ornek)}"


for ad in ("bert_test_kumesi.jsonl", "gercek_yorum_kontrol.jsonl"):
    ornek = [json.loads(s) for s in open(ad, encoding="utf-8") if s.strip()]
    print(f"== {ad} ({len(ornek)})  olumlu_esik={OLUMLU_ESIK}")
    print("  bolmesiz :", olc(ornek, bolmesiz))
    print("  bolme    :", olc(ornek, bolme))
    print("  korumali :", olc(ornek, lambda m: bolme(m, koruma=True)))
