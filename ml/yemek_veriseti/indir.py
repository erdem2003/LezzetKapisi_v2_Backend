"""Adım 1 — kaynaklar.yaml'daki Universe setlerini YOLOv8 formatında ham/ altına indirir.

Kullanım:
    python ml/yemek_veriseti/indir.py            # hepsini indir (var olanları atlar)
    python ml/yemek_veriseti/indir.py poloplus   # sadece belirtilen kaynak(lar)
"""
from __future__ import annotations

import sys

from ortak import HAM, api_anahtari, kaynaklar


def main(secilenler: list[str]) -> int:
    from roboflow import Roboflow  # pip install roboflow

    rf = Roboflow(api_key=api_anahtari())
    HAM.mkdir(parents=True, exist_ok=True)
    hatalar = []

    for k in kaynaklar():
        if secilenler and k["ad"] not in secilenler:
            continue
        hedef = HAM / k["ad"]
        if k["tur"] == "yerel":
            durum = "VAR" if (hedef / "data.yaml").is_file() else "EKSİK — elle koyulmalı"
            print(f"[yerel] {k['ad']}: {durum} ({hedef})")
            continue
        if (hedef / "data.yaml").is_file():
            print(f"[atla]  {k['ad']}: zaten indirilmiş")
            continue
        print(f"[indir] {k['ad']}: {k['workspace']}/{k['proje']} v{k['surum']}")
        try:
            (rf.workspace(k["workspace"])
               .project(k["proje"])
               .version(k["surum"])
               .download("yolov8", location=str(hedef), overwrite=False))
        except Exception as hata:  # tek kaynağın hatası diğerlerini durdurmasın
            print(f"[HATA]  {k['ad']}: {hata}")
            hatalar.append(k["ad"])

    if hatalar:
        print(f"\nİndirilemeyenler: {', '.join(hatalar)}")
        return 1
    print("\nTamam. Sıradaki adım: python ml/yemek_veriseti/analiz.py")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
