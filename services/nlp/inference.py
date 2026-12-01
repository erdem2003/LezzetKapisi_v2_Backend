"""
Çıkarım — metin → etiket indeksleri (eski projedeki predict + calculate_output birleşimi).

  clean_text → tokenize (max_length=128) → model (sigmoid olasılıklar) → eşik 0.2 üstü indeksler.
  Hiçbir etiket eşiği geçemezse → [7] (belirsiz).
"""

import re

import torch

from services.nlp.nlp_model import model, tokenizer
from services.nlp.preprocess import clean_text

# 0.5 → 0.2 (2026-10-09, #38): 0.5'te model çekingendi (precision 0,75 / recall 0,66, gerçek
# şikâyetleri "belirsiz"e atıyordu). 102 bağımsız örnekte 2 katlı çapraz doğrulama: 0.2, iki
# yarının da en kötüsünü en yükseğe taşıyan tek eşik (mikro F1 0,65→0,78 ve 0,76→0,84; precision
# 0,815). Etiket başına eşik reddedildi: katlar arasında 0,15↔0,70 oynuyordu (100 örnekte ezber).
# Ayrıntı: tests/olcum/bert_olcum.json · scripts/bert_olcum.py · hafiza/faz4.md #38.
_THRESHOLD = 0.2
_BELIRSIZ = 7   # LABELS[7] = "belirsiz"


def predict_probs(text: str) -> list[float]:
    """Her etiket için sigmoid olasılığı (0–1) döner."""
    cleaned = clean_text(text)
    inputs = tokenizer(
        cleaned,
        padding="max_length",
        truncation=True,
        max_length=128,
        return_tensors="pt",
    )
    with torch.no_grad():
        outputs = model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"])
    return outputs.numpy().tolist()[0]


# Test raporu #5 (2026-11-26): çok-konulu yorumda ("yemek soğuktu, porsiyon küçüktü, fiyat
# pahalı") model yalnız baskın şikâyeti yakalıyordu. Yorum cümleciklere de bölünür ve her
# cümleciğin GÜÇLÜ etiketleri (> _PARCA_ESIK) tüm metnin etiketlerine eklenir. Cümlecik eşiği
# tüm-metin eşiğinden yüksek: kısa parçalar tek başına daha "atak" tahmin veriyor; 0.2'de
# tek-konulu yorumlara yanlış etiket ekliyordu (precision 0,815→0,748).
# Aynı 102 örnekte (tests/olcum/bert_test_kumesi.jsonl, scripts/bert_bolme_karsilastir.py):
#   bölmesiz            P 0,815 R 0,808 F1 0,812 tam 71/102
#   parça eşiği 0.4–0.7 HER değerde dört metrik birden daha iyi; 0.5: P 0,827 R 0,875 F1 0,850 tam 74
# Tek noktada değil geniş bir platoda iyileştiği için ezber riski düşük (#38'deki etiket başına
# eşik katlar arasında 0,15↔0,70 oynuyordu; burada 0.4–0.7 aralığının tamamı kazanıyor).
#
# OLUMLU KORUMASI (2026-12-01): yerel veritabanındaki gerçek yorumlarla kuru çalıştırma, kısa ve
# OLUMLU cümleciklerin ("porsiyon doyurucuydu", "ambalajı özenliydi") yalnız konu kelimesi geçtiği
# için şikâyet etiketi aldığını gösterdi — 102'lik set bu tür cümle içermediği için yakalamamıştı.
# Genel-olumlu olasılığı _OLUMLU_KORUMA'yı aşan cümlecikten ŞİKÂYET etiketi alınmaz.
#   tests/olcum/bert_test_kumesi.jsonl (102)     bölme F1 0,850 tam 74 → korumalı F1 0,854 tam 75
#   tests/olcum/gercek_yorum_kontrol.jsonl (17)  bölme F1 0,766 tam 7  → korumalı F1 0,800 tam 9
#   (bölmesiz: 0,812/71 ve 0,744/8). 0,5 ve 0,7'de koruma bu cümlelerde hiç devreye girmiyor.
# UYARI: 17'lik set küçük ve etiketleri bu çalışmada elle konuldu; asıl sınır modelin kendisi —
# bölmesiz yöntem bile gerçek olumlu yorumlarda kesinlik 0,696 veriyor (konu kelimesi = şikâyet
# karışıklığı). Kalıcı çözüm, olumlu konu cümleleri içeren veriyle yeniden eğitim.
#
# OLUMLU-BASKIN TÜM METİN (2026-12-01): kalan yanlışların kaynağı bölme değil tüm-metin eşiğiydi
# ("Ambalajı özenliydi, sıcak geldi": olumlu 0,66 ama hijyen 0,37 > 0,2). Tüm metin açıkça olumluysa
# (> _OLUMLU_BASKIN) şikâyet etiketi için 0,2 değil _PARCA_ESIK (0,5) istenir. Karışık yorumdaki
# gerçek şikâyet kaybolmaz: o, olumsuz CÜMLECİKTEN bölmeyle gelir ("…ama fiyatlar yüksek").
#   102'lik set:   F1 0,854 tam 75 → 0,861 tam 77   (recall değişmedi, 0,875)
#   17'lik gerçek: F1 0,800 tam 9  → 0,878 tam 13   (0,5–0,6 platoda aynı; 0,7'de düşüyor)
_PARCA_ESIK = 0.5
_OLUMLU_KORUMA = 0.3
_OLUMLU_BASKIN = 0.5
_OLUMLU = 6       # LABELS[6] = "genel_olumlu"
_AYIRICI = re.compile(r"[.,;!?]+|\s(?:ve|ama|fakat|ancak|ayrıca)\s", re.IGNORECASE)


def classify(text: str) -> list[int]:
    """Metni sınıflandırır → eşiği geçen etiket indeksleri. Hiçbiri geçmezse [7] (belirsiz).

    Tüm metnin etiketleri (> _THRESHOLD) ∪ her cümleciğin (en az 2 kelime) güçlü etiketleri
    (> _PARCA_ESIK); olumlu bir cümlecikten yalnız olumlu etiketi alınır. Tek cümlelik yorumda
    ek çağrı yapılmaz."""
    tum = predict_probs(text)
    if tum[_OLUMLU] > _OLUMLU_BASKIN:
        # Olumlu-baskın metin: şikâyet için güçlü kanıt iste (yukarıdaki not).
        labels = {i for i, p in enumerate(tum)
                  if p > (_THRESHOLD if i in (_OLUMLU, _BELIRSIZ) else _PARCA_ESIK)}
    else:
        labels = {i for i, p in enumerate(tum) if p > _THRESHOLD}
    parcalar =[p.strip() for p in _AYIRICI.split(text) if len(p.split()) >= 2]
    if len(parcalar) > 1:
        for parca in parcalar:
            olas = predict_probs(parca)
            yeni = {i for i, p in enumerate(olas) if p > _PARCA_ESIK}
            if olas[_OLUMLU] > _OLUMLU_KORUMA:
                yeni &= {_OLUMLU}
            labels |= yeni
    labels.discard(_BELIRSIZ)
    return sorted(labels) if labels else [_BELIRSIZ]
