"""
8 yorum etiketi (eski projeyle birebir; sıra ÖNEMLİ — business_stats.labels[8] ile hizalı).

Index → anlam:
  0 hijyen · 1 kurye · 2 kotu_lezzet · 3 porsiyon · 4 eksik_urun ·
  5 fiyat_problemi · 6 genel_olumlu · 7 belirsiz
Hiçbir etiket eşiği (0.2, #38 ölçümü) geçemezse → [7] (belirsiz).
"""

LABELS = [
    "hijyen",
    "kurye",
    "kotu_lezzet",
    "porsiyon",
    "eksik_urun",
    "fiyat_problemi",
    "genel_olumlu",
    "belirsiz",
]
