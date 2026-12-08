"""Veri seti betiklerinin ortak yardımcıları (yol, yaml, etiket normalizasyonu)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

KOK = Path(__file__).resolve().parent
_ENV_DOSYASI = KOK.parent.parent / ".env"


def env_degeri(anahtar: str) -> str | None:
    """Önce ortam değişkeni, sonra backend kökündeki .env."""
    deger = os.environ.get(anahtar)
    if deger:
        return deger
    if _ENV_DOSYASI.is_file():
        for satir in _ENV_DOSYASI.read_text(encoding="utf-8").splitlines():
            satir = satir.strip()
            if satir.startswith(anahtar + "="):
                return satir.split("=", 1)[1].strip().strip('"').strip("'")
    return None


# Veri büyük (GB'lar): YEMEK_VERI_DIZINI ile başka diske alınabilir (ör. D:/yemek_veriseti).
VERI = Path(env_degeri("YEMEK_VERI_DIZINI") or KOK)
HAM = VERI / "ham"            # indirilen kaynaklar (git'e girmez)
BIRLESIK = VERI / "birlesik"  # eğitime hazır birleşik set (git'e girmez)
RAPOR = KOK / "rapor"         # analiz ve birleştirme raporları (git'e girer)
BOLUMLER = ("train", "valid", "test")
GORSEL_UZANTILARI = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

_TR = str.maketrans("çğıİöşüÇĞÖŞÜ", "cgiiosucgosu")


def normalize(etiket: str) -> str:
    """'Servis Döner' -> 'servis_doner', 'Cıg_Kofte' -> 'cig_kofte'."""
    s = etiket.strip().translate(_TR).lower()
    for ayirici in (" ", "-", "."):
        s = s.replace(ayirici, "_")
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")


def yaml_oku(yol: Path) -> dict:
    with open(yol, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def hedef_siniflar() -> list[str]:
    return yaml_oku(KOK / "siniflar.yaml")["siniflar"]


def kaynaklar() -> list[dict]:
    return yaml_oku(KOK / "kaynaklar.yaml")["kaynaklar"]


def esleme_tablosu(kaynak_adi: str) -> dict[str, str | None]:
    """Normalize etiket -> hedef sınıf adı (None = bilerek atılır)."""
    e = yaml_oku(KOK / "esleme.yaml")
    tablo = dict(e.get("genel") or {})
    tablo.update((e.get("kaynak_ozel") or {}).get(kaynak_adi) or {})
    return tablo


def kaynak_sinif_adlari(kaynak_dizini: Path) -> list[str]:
    """Kaynağın data.yaml'ındaki sınıf adları (liste ya da {idx: ad} sözlüğü)."""
    adlar = yaml_oku(kaynak_dizini / "data.yaml")["names"]
    if isinstance(adlar, dict):
        return [adlar[k] for k in sorted(adlar, key=int)]
    return list(adlar)


def etiket_dosyalari(kaynak_dizini: Path):
    """(bölüm, görsel_yolu, etiket_yolu) üretir; etiketi olmayan görseller atlanır."""
    for bolum in BOLUMLER:
        gorsel_dizini = kaynak_dizini / bolum / "images"
        if not gorsel_dizini.is_dir():
            continue
        for gorsel in sorted(gorsel_dizini.iterdir()):
            if gorsel.suffix.lower() not in GORSEL_UZANTILARI:
                continue
            etiket = kaynak_dizini / bolum / "labels" / (gorsel.stem + ".txt")
            if etiket.is_file():
                yield bolum, gorsel, etiket


def api_anahtari() -> str:
    """ROBOFLOW_API_KEY: önce ortam değişkeni, sonra backend kökündeki .env."""
    anahtar = env_degeri("ROBOFLOW_API_KEY")
    if anahtar:
        return anahtar
    raise SystemExit(
        "ROBOFLOW_API_KEY bulunamadı. Backend kökündeki .env dosyasına "
        "ROBOFLOW_API_KEY=... satırını ekle."
    )
