"""Adım 2 — indirilen kaynakları sayar, eşleme tablosunu denetler.

Çıktı: rapor/analiz.md
  - her kaynak için: orijinal etiket, normalize hali, hedef sınıf, kutu ve görsel sayısı
  - ESLENMEMIS etiketler (esleme.yaml'a eklenmesi gerekebilir)
  - hedef sınıf başına toplam (kopya ayıklamadan ÖNCE, kaba tahmin)

Birleştirmeden önce mutlaka çalıştır ve "Eşlenmemiş" listesini gözden geçir:
hedef bir yemek farklı adla gelmişse ve eşlenmezse, o görsellerde etiketsiz
kalır ve modele "bu yemek değil" diye öğretilir.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from ortak import (HAM, RAPOR, esleme_tablosu, etiket_dosyalari, hedef_siniflar,
                   kaynak_sinif_adlari, kaynaklar, normalize)


def main() -> int:
    hedefler = hedef_siniflar()
    satirlar = ["# Kaynak analizi\n"]
    hedef_kutu = Counter()
    hedef_gorsel = Counter()
    hedef_kaynak = defaultdict(set)
    eslenmemis = Counter()

    for k in kaynaklar():
        dizin = HAM / k["ad"]
        if not (dizin / "data.yaml").is_file():
            satirlar.append(f"## {k['ad']} — İNDİRİLMEMİŞ\n")
            continue
        adlar = kaynak_sinif_adlari(dizin)
        tablo = esleme_tablosu(k["ad"])
        kutu = Counter()
        gorsel = Counter()
        toplam_gorsel = 0

        for _, _, etiket in etiket_dosyalari(dizin):
            toplam_gorsel += 1
            gorulen = set()
            for satir in etiket.read_text(encoding="utf-8").splitlines():
                parca = satir.split()
                if not parca:
                    continue
                idx = int(parca[0])
                kutu[idx] += 1
                gorulen.add(idx)
            for idx in gorulen:
                gorsel[idx] += 1

        satirlar.append(f"## {k['ad']} — {toplam_gorsel} görsel, {len(adlar)} sınıf\n")
        satirlar.append("| orijinal | normalize | hedef | kutu | görsel |")
        satirlar.append("|---|---|---|---:|---:|")
        for idx, ad in enumerate(adlar):
            n = normalize(ad)
            if n in tablo:
                hedef = tablo[n]
                hedef_yazi = hedef if hedef else "_(bilerek atılıyor)_"
            else:
                hedef = None
                hedef_yazi = "**EŞLENMEMİŞ**"
                eslenmemis[(k["ad"], ad)] += kutu[idx]
            if hedef and hedef not in hedefler:
                raise SystemExit(f"esleme.yaml hatası: '{n}' -> '{hedef}' siniflar.yaml'da yok")
            if hedef:
                hedef_kutu[hedef] += kutu[idx]
                hedef_gorsel[hedef] += gorsel[idx]
                hedef_kaynak[hedef].add(k["ad"])
            satirlar.append(f"| {ad} | `{n}` | {hedef_yazi} | {kutu[idx]} | {gorsel[idx]} |")
        satirlar.append("")

    satirlar.append("## Eşlenmemiş etiketler (kutu sayısına göre)\n")
    satirlar.append("Hedef bir yemekse `esleme.yaml`'a ekle, değilse `null` olarak işaretle.\n")
    satirlar.append("| kaynak | etiket | kutu |")
    satirlar.append("|---|---|---:|")
    for (kaynak, ad), n in eslenmemis.most_common():
        satirlar.append(f"| {kaynak} | {ad} | {n} |")

    satirlar.append("\n## Hedef sınıf toplamları (kopya ayıklamadan önce)\n")
    satirlar.append("| food_id | sınıf | görsel | kutu | kaynaklar | durum |")
    satirlar.append("|---:|---|---:|---:|---|---|")
    for i, s in enumerate(hedefler):
        g = hedef_gorsel[s]
        durum = "✅" if g >= 300 else ("🟡 az" if g >= 100 else "🔴 yetersiz")
        satirlar.append(f"| {i + 1} | {s} | {g} | {hedef_kutu[s]} | "
                        f"{', '.join(sorted(hedef_kaynak[s])) or '—'} | {durum} |")

    RAPOR.mkdir(parents=True, exist_ok=True)
    cikti = RAPOR / "analiz.md"
    cikti.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    print(f"Rapor: {cikti}")
    print(f"Eşlenmemiş etiket sayısı: {len(eslenmemis)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
