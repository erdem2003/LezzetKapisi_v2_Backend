"""
Çıkarım — metin → etiket indeksleri (eski projedeki predict + calculate_output birleşimi).

  clean_text → tokenize (max_length=128) → model (sigmoid olasılıklar) → eşik 0.5 üstü indeksler.
  Hiçbir etiket eşiği geçemezse → [7] (belirsiz).
"""

import torch

from services.nlp.nlp_model import model, tokenizer
from services.nlp.preprocess import clean_text

_THRESHOLD = 0.5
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


def classify(text: str) -> list[int]:
    """Metni sınıflandırır → eşiği geçen etiket indeksleri. Hiçbiri geçmezse [7] (belirsiz)."""
    probs = predict_probs(text)
    labels = [i for i, p in enumerate(probs) if p > _THRESHOLD]
    return labels if labels else [_BELIRSIZ]
