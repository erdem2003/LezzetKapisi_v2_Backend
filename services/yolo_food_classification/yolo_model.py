"""
YOLO modeli (ultralytics) — best.pt bu modül İÇE AKTARILINCA belleğe BİR KEZ yüklenir.

Ağırlık dosyası bu klasörde (best.pt). Yol, çalışma dizininden bağımsız olsun diye
__file__'a göre çözülür (servisi proje kökünden `python -m ...` ile çalıştırıyoruz).
"""

from pathlib import Path

from ultralytics import YOLO

_WEIGHTS = Path(__file__).resolve().parent / "best.pt"

# Model açılışta yüklenir (ilk import). Sınıf adları: model.names (food_categories seed'i için).
model = YOLO(str(_WEIGHTS))
