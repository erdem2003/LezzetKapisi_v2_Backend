"""
Yorum ön-işleme (eski projeden birebir). Model bu temizlenmiş metinle eğitildi → çıkarımda
da AYNI temizlik uygulanmalı (tutarlılık şart).

  - küçük harfe indir
  - URL'leri at
  - Türkçe harf + boşluk DIŞINDAKİ her şeyi (rakam/noktalama/emoji) at
  - fazla boşlukları tek boşluğa indir
"""

import re


def clean_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"http\S+", "", text)
    text = re.sub(r"[^a-zçğıöşü\s]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text
