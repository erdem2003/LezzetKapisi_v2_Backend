"""Adım 3 — kaynakları tek bir YOLO setinde birleştirir.

Ne yapar:
  1. Her kutunun sınıfını esleme.yaml ile hedef sınıfa çevirir; eşlenmeyen kutuları atar.
     Hiç hedef kutusu kalmayan görsel alınmaz.
  2. Kopya ayıklama: aynı görsel iki kaynakta varsa (dHash eşit) bir kez alınır.
  3. Bölme: Roboflow'un çoğalttığı kopyalar (aynı kök dosya adı, '.rf.' öncesi) aynı
     bölüme düşer; böylece eğitim görselinin bir kopyası teste sızmaz.
     Oran ~%80 train / %10 valid / %10 test, deterministik (her çalıştırmada aynı).
  4. birlesik/ altına yazar (mümkünse hard link, yer kaplamaz) + data.yaml + rapor/birlesik.md

Kullanım:
    python ml/yemek_veriseti/birlestir.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
from collections import Counter, defaultdict

import yaml
from PIL import Image

from ortak import (BIRLESIK, BOLUMLER, HAM, RAPOR, esleme_tablosu, etiket_dosyalari,
                   hedef_siniflar, kaynak_sinif_adlari, kaynaklar, normalize)

MIN_GORSEL = 300  # sınıf başına hedef alt sınır (raporda uyarı için)


def dhash(yol, boyut: int = 8) -> int:
    with Image.open(yol) as img:
        g = img.convert("L").resize((boyut + 1, boyut), Image.Resampling.LANCZOS)
        p = list(g.tobytes())  # "L" modunda piksel başına 1 bayt
    bitler = 0
    for y in range(boyut):
        for x in range(boyut):
            bitler = (bitler << 1) | (p[y * (boyut + 1) + x] > p[y * (boyut + 1) + x + 1])
    return bitler


def grup_anahtari(kaynak: str, dosya_adi: str) -> str:
    """'abc_jpg.rf.123.jpg' -> 'kaynak/abc_jpg' (çoğaltılmış kopyalar aynı grupta)."""
    kok = dosya_adi.split(".rf.")[0]
    return f"{kaynak}/{kok}"


def bolum_sec(grup: str) -> str:
    n = int(hashlib.md5(grup.encode()).hexdigest(), 16) % 100
    return "test" if n < 10 else ("valid" if n < 20 else "train")


def baglan_ya_da_kopyala(kaynak, hedef) -> None:
    try:
        os.link(kaynak, hedef)
    except OSError:
        shutil.copy2(kaynak, hedef)


def main() -> int:
    hedefler = hedef_siniflar()
    hedef_idx = {s: i for i, s in enumerate(hedefler)}

    if BIRLESIK.exists():
        shutil.rmtree(BIRLESIK)
    for b in BOLUMLER:
        (BIRLESIK / b / "images").mkdir(parents=True)
        (BIRLESIK / b / "labels").mkdir(parents=True)

    gorulen_hash: dict[int, str] = {}
    sayac = {"alinan": 0, "kopya": 0, "hedefsiz": 0, "bozuk": 0}
    sinif_gorsel = {b: Counter() for b in BOLUMLER}
    sinif_kutu = Counter()
    kaynak_katki = defaultdict(Counter)

    for k in kaynaklar():
        dizin = HAM / k["ad"]
        if not (dizin / "data.yaml").is_file():
            print(f"[atla] {k['ad']}: indirilmemiş")
            continue
        adlar = kaynak_sinif_adlari(dizin)
        tablo = esleme_tablosu(k["ad"])
        cevir = {}
        for i, ad in enumerate(adlar):
            hedef = tablo.get(normalize(ad))
            if hedef:
                cevir[i] = hedef_idx[hedef]
        print(f"[birleştir] {k['ad']}: {len(cevir)}/{len(adlar)} sınıf eşlendi")

        for _, gorsel, etiket in etiket_dosyalari(dizin):
            yeni_satirlar = []
            for satir in etiket.read_text(encoding="utf-8").splitlines():
                parca = satir.split()
                if parca and int(parca[0]) in cevir:
                    yeni_satirlar.append(" ".join([str(cevir[int(parca[0])])] + parca[1:]))
            if not yeni_satirlar:
                sayac["hedefsiz"] += 1
                continue
            try:
                h = dhash(gorsel)
            except Exception:
                sayac["bozuk"] += 1
                continue
            if h in gorulen_hash:
                sayac["kopya"] += 1
                continue

            grup = grup_anahtari(k["ad"], gorsel.name)
            gorulen_hash[h] = grup
            bolum = bolum_sec(grup)
            yeni_ad = f"{k['ad']}__{gorsel.stem}"
            baglan_ya_da_kopyala(gorsel, BIRLESIK / bolum / "images" / (yeni_ad + gorsel.suffix.lower()))
            (BIRLESIK / bolum / "labels" / (yeni_ad + ".txt")).write_text(
                "\n".join(yeni_satirlar) + "\n", encoding="utf-8")

            sayac["alinan"] += 1
            siniflar_burada = {int(s.split()[0]) for s in yeni_satirlar}
            for c in siniflar_burada:
                sinif_gorsel[bolum][c] += 1
                kaynak_katki[c][k["ad"]] += 1
            for s in yeni_satirlar:
                sinif_kutu[int(s.split()[0])] += 1

    with open(BIRLESIK / "data.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump({
            "path": str(BIRLESIK),
            "train": "train/images",
            "val": "valid/images",
            "test": "test/images",
            "nc": len(hedefler),
            "names": hedefler,
        }, f, allow_unicode=True, sort_keys=False)

    rapor = ["# Birleşik veri seti raporu\n",
             f"- Alınan görsel: **{sayac['alinan']}**",
             f"- Kopya olduğu için atlanan: {sayac['kopya']}",
             f"- Hedef sınıf içermediği için atlanan: {sayac['hedefsiz']}",
             f"- Okunamayan/bozuk: {sayac['bozuk']}\n",
             "| food_id | sınıf | train | valid | test | toplam görsel | kutu | kaynak katkısı | durum |",
             "|---:|---|---:|---:|---:|---:|---:|---|---|"]
    zayiflar = []
    for i, s in enumerate(hedefler):
        tr, va, te = (sinif_gorsel[b][i] for b in BOLUMLER)
        toplam = tr + va + te
        katki = ", ".join(f"{ad} {n}" for ad, n in kaynak_katki[i].most_common())
        durum = "✅" if toplam >= MIN_GORSEL else "🔴 az"
        if toplam < MIN_GORSEL:
            zayiflar.append(s)
        rapor.append(f"| {i + 1} | {s} | {tr} | {va} | {te} | {toplam} | {sinif_kutu[i]} | {katki or '—'} | {durum} |")
    if zayiflar:
        rapor.append(f"\n**{MIN_GORSEL} görselin altında kalan sınıflar:** {', '.join(zayiflar)}")

    RAPOR.mkdir(parents=True, exist_ok=True)
    (RAPOR / "birlesik.md").write_text("\n".join(rapor) + "\n", encoding="utf-8")
    print(f"\nAlınan {sayac['alinan']} görsel, kopya {sayac['kopya']}, hedefsiz {sayac['hedefsiz']}")
    print(f"data.yaml: {BIRLESIK / 'data.yaml'}")
    print(f"Rapor: {RAPOR / 'birlesik.md'}")
    if zayiflar:
        print(f"UYARI — az verili sınıflar: {', '.join(zayiflar)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
