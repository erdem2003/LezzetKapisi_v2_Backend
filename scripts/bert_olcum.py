"""
#38 — BERT yorum sınıflandırıcısının ölçümü (model-olcum skill'i).

Çok-etiketli görev: etiket bazında precision/recall/F1 + mikro/makro ortalama + Hamming kaybı,
ardından etiket başına eşik taraması (0.05–0.95). Düz "accuracy" raporlanmaz: 8 etiketin çoğu
0 olduğu için anlamsız yüksek çıkar.

Test kümesi: tests/olcum/bert_test_kumesi.jsonl — eğitim verisinden BAĞIMSIZ, elle yazılıp elle
etiketlenmiş Türkçe restoran yorumları (eğitim verisi depoda yok). Bu yüzden sonuç "modelin bu
alandaki genelleme başarısı" diye okunmalı; eğitimdeki doğrulama skoruyla karıştırılmamalı.

Çalıştırma (model ve torch nlp konteynerinde):
    docker cp scripts/bert_olcum.py lezzet-nlp:/app/bert_olcum.py
    docker cp tests/olcum/bert_test_kumesi.jsonl lezzet-nlp:/app/bert_test_kumesi.jsonl
    docker exec lezzet-nlp python bert_olcum.py bert_test_kumesi.jsonl > tests/olcum/bert_olcum.json
"""

import json
import sys

from services.nlp.inference import predict_probs
from services.nlp.labels import LABELS

BELIRSIZ = LABELS.index("belirsiz")


def etiketle(olasiliklar: list[float], esikler: list[float]) -> set[int]:
    """Üretimdeki kuralın aynısı: eşiği geçen yoksa [belirsiz]."""
    secilen = {i for i, p in enumerate(olasiliklar) if p > esikler[i]}
    return secilen or {BELIRSIZ}


def olc(ornekler: list[dict], olas: list[list[float]], esikler: list[float]) -> dict:
    tp = [0] * len(LABELS); fp = [0] * len(LABELS); fn = [0] * len(LABELS); destek = [0] * len(LABELS)
    hamming = 0
    tam_isabet = 0
    for o, p in zip(ornekler, olas):
        gercek = {LABELS.index(e) for e in o["etiketler"]}
        tahmin = etiketle(p, esikler)
        for i in range(len(LABELS)):
            g, t = i in gercek, i in tahmin
            destek[i] += g
            tp[i] += g and t; fp[i] += t and not g; fn[i] += g and not t
            hamming += g != t
        tam_isabet += gercek == tahmin

    def prf(t, f_p, f_n):
        p = t / (t + f_p) if t + f_p else 0.0
        r = t / (t + f_n) if t + f_n else 0.0
        return p, r, (2 * p * r / (p + r) if p + r else 0.0)

    satirlar = []
    for i, ad in enumerate(LABELS):
        p, r, f = prf(tp[i], fp[i], fn[i])
        satirlar.append({"etiket": ad, "precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3),
                         "destek": destek[i], "esik": esikler[i]})
    mp, mr, mf = prf(sum(tp), sum(fp), sum(fn))
    return {
        "etiketler": satirlar,
        "mikro": {"precision": round(mp, 3), "recall": round(mr, 3), "f1": round(mf, 3)},
        "makro_f1": round(sum(s["f1"] for s in satirlar) / len(satirlar), 3),
        "hamming_kaybi": round(hamming / (len(ornekler) * len(LABELS)), 4),
        "tam_isabet_orani": round(tam_isabet / len(ornekler), 3),
    }


def esik_tara(ornekler, olas) -> list[float]:
    """Her etiket için, diğer eşikler 0.5'te sabitken F1'i en yüksek yapan eşik.
    Eşitlikte 0.5'e en yakın olan seçilir (gereksiz sapma olmasın)."""
    en_iyi = [0.5] * len(LABELS)
    adaylar = [round(x * 0.05, 2) for x in range(1, 20)]
    for i in range(len(LABELS)):
        if i == BELIRSIZ:
            continue                  # belirsiz "hiçbiri geçmedi" kuralıyla da üretiliyor
        skor = []
        for e in adaylar:
            es = [0.5] * len(LABELS); es[i] = e
            f1 = olc(ornekler, olas, es)["etiketler"][i]["f1"]
            skor.append((f1, -abs(e - 0.5), e))
        en_iyi[i] = max(skor)[2]
    return en_iyi


def main() -> None:
    yol = sys.argv[1] if len(sys.argv) > 1 else "bert_test_kumesi.jsonl"
    ornekler = [json.loads(s) for s in open(yol, encoding="utf-8") if s.strip()]
    olas = [predict_probs(o["metin"]) for o in ornekler]
    varsayilan = olc(ornekler, olas, [0.5] * len(LABELS))
    esikler = esik_tara(ornekler, olas)
    ayarli = olc(ornekler, olas, esikler)
    # Çapraz doğrulama: eşikleri AYNI örneklerde seçip ölçmek iyimser çıkar. Kümeyi ikiye böl
    # (çift/tek sıra), birinde seç diğerinde ölç, iki yönün ortalaması dürüst kazançtır.
    cv = []
    for secim, olcum in ((0, 1), (1, 0)):
        s_o = [o for k, o in enumerate(ornekler) if k % 2 == secim]
        s_p = [p for k, p in enumerate(olas) if k % 2 == secim]
        o_o = [o for k, o in enumerate(ornekler) if k % 2 == olcum]
        o_p = [p for k, p in enumerate(olas) if k % 2 == olcum]
        es = esik_tara(s_o, s_p)
        cv.append({"esikler": es, "olcum_yarisi_0_5": olc(o_o, o_p, [0.5] * len(LABELS))["mikro"]["f1"],
                   "olcum_yarisi_ayarli": olc(o_o, o_p, es)["mikro"]["f1"]})
    hatalar = []
    for o, p in zip(ornekler, olas):
        tahmin = sorted(LABELS[i] for i in etiketle(p, [0.5] * len(LABELS)))
        if tahmin != sorted(o["etiketler"]):
            hatalar.append({"metin": o["metin"], "gercek": o["etiketler"], "tahmin": tahmin})
    print(json.dumps({
        "ornek_sayisi": len(ornekler),
        "esik_0_5": varsayilan,
        "ayarli_esikler": esikler,
        "esik_ayarli": ayarli,
        "capraz_dogrulama": cv,
        "hatali_ornekler": hatalar,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
