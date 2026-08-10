"""
BERT çok-etiketli sınıflandırma modeli (eski projeden birebir taşındı).

Türkçe BERT (dbmdz/bert-base-turkish-cased) üzerine ince ayar: son 2 encoder katmanı +
dropout + linear kafa, sigmoid ile çok-etiketli çıktı (her etiket bağımsız 0–1 olasılık).
Ağırlıklar best_model.pt'ten yüklenir (bkz. nlp_model.py).
"""

import os

# transformers'ı PyTorch'a kilitle (TensorFlow/Flax import edilmesin) — bkz. nlp_model.py notu.
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")

import torch
import torch.nn as nn
from transformers import BertModel


class BertMultiLabel(nn.Module):
    def __init__(self, n_labels: int = 8):
        super().__init__()
        self.bert = BertModel.from_pretrained("dbmdz/bert-base-turkish-cased")

        # Gövde donuk; yalnızca son 2 encoder katmanı ince ayarlıydı (eğitimdeki gibi).
        for param in self.bert.parameters():
            param.requires_grad = False
        for param in self.bert.encoder.layer[-2:].parameters():
            param.requires_grad = True

        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(self.bert.config.hidden_size, n_labels)

    def forward(self, input_ids, attention_mask):
        out = self.bert(input_ids=input_ids, attention_mask=attention_mask)
        pooled = out.pooler_output
        x = self.dropout(pooled)
        return torch.sigmoid(self.fc(x))
