"""
BERT modeli + tokenizer — bu modül İÇE AKTARILINCA belleğe BİR KEZ yüklenir (YOLO servisindeki
yolo_model.py deseninin aynısı).

Ağırlık dosyası (best_model.pt) bu klasörde; yol __file__'a göre çözülür (servisi proje kökünden
`python -m ...` ile çalıştırıyoruz). Tokenizer ve BERT gövdesi ilk çalıştırmada HuggingFace'ten
indirilir (dbmdz/bert-base-turkish-cased, ~yüz MB'lar) — sonra yerel cache'ten gelir.
"""

import os

# transformers'ı PyTorch'a KİLİTLE: TensorFlow/Flax'ı import ETMESİN. (Sistemde tensorflow kuruluysa
# transformers otomatik TF'yi import edip h5py→numpy ABI çakışmasıyla patlıyor.) İlk transformers
# import'undan ÖNCE ayarlanmalı.
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")

from pathlib import Path

import torch
from transformers import BertTokenizer

from services.nlp.bert_multilabel import BertMultiLabel
from services.nlp.labels import LABELS

_WEIGHTS = Path(__file__).resolve().parent / "best_model.pt"

# Model açılışta yüklenir (ilk import). CPU'da çalışır (map_location="cpu").
model = BertMultiLabel(n_labels=len(LABELS))
model.load_state_dict(torch.load(str(_WEIGHTS), map_location="cpu"))
model.eval()   # çıkarım modu (dropout kapalı, deterministik)

tokenizer = BertTokenizer.from_pretrained("dbmdz/bert-base-turkish-cased")
