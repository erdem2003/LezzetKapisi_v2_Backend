"""
OpenAPI şemalarını dosyaya döker (#F5).

    python -m scripts.openapi              # docs/openapi/<servis>.json
    python -m scripts.openapi --ozet       # yalnızca uç sayılarını yazdır

NEDEN DOSYAYA:
  Teslim dokümanının bir parçası "hangi uçlar var" sorusunun cevabıdır. Servis ayakta
  değilken de bu cevabın elde olması gerekiyor (rapor yazarken 8 servisi ayağa
  kaldırmak zorunda kalmamak için). Şema uygulamadan ÜRETİLİR, elle yazılmaz —
  yani kodla asla tutarsız kalamaz.

NOT: Gateway üzerinde TEK birleşik Swagger sayfası **#43**'te (`faz4.md`) planlanıyor.
Bu betik onun ham girdisidir; ikisi birlikte yapılırsa iş tek seferde biter.

Uygulamaları IMPORT eder (ağ/veritabanı gerekmez): FastAPI şemayı rota tanımlarından
üretir, hiçbir bağlantı açılmaz.

⚠️ İSTİSNA — NLP ve YOLO: bu iki servisin model dosyası MODÜL İÇE AKTARILIRKEN belleğe
yükleniyor (nlp_model.py / yolo_model.py, bilinçli bir karar: ilk istek yavaş olmasın).
Şema üretmek için 500 MB model yüklemek anlamsız, üstelik torch kurulu olmayan bir
ortamda hiç çalışmaz. Bu yüzden ikisi VARSAYILAN OLARAK ATLANIR; `--tumu` ile eklenir.
İkisinin toplam DIŞA AÇIK ucu zaten yok (yalnızca internal/JWT'li birer uç).
"""

import argparse
import importlib
import json
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
CIKTI = KOK / "docs" / "openapi"

# servis adı → FastAPI uygulamasının modül yolu
SERVISLER = {
    "auth": "services.auth.main",
    "user": "services.user.main",
    "business": "services.business.main",
    "menu": "services.menu.main",
    "media": "services.media.main",
    "chatbot": "services.chatbot.main",
}

# Model yükleyen servisler — yalnızca --tumu ile.
AGIR_SERVISLER = {
    "nlp": "services.nlp.main",
    "food-classification": "services.yolo_food_classification.main",
}


def sema(modul_yolu: str) -> dict:
    modul = importlib.import_module(modul_yolu)
    return modul.app.openapi()


def uc_sayisi(s: dict) -> tuple[int, int]:
    """(toplam uç, internal uç). Internal uçlar gateway tarafından dışarı kapatılır;
    ayrı sayılıyor ki 'kaç uç dışarı açık' sorusunun cevabı net olsun."""
    toplam = ic = 0
    for yol, metotlar in s.get("paths", {}).items():
        n = len([m for m in metotlar if m in ("get", "post", "put", "patch", "delete")])
        toplam += n
        if "/internal/" in yol or yol.endswith("/internal"):
            ic += n
    return toplam, ic


def main() -> None:
    ayristirici = argparse.ArgumentParser(description="OpenAPI şemalarını üret")
    ayristirici.add_argument("--ozet", action="store_true", help="dosya yazma, yalnızca say")
    ayristirici.add_argument("--tumu", action="store_true",
                             help="NLP ve YOLO'yu da dahil et (model yükler, yavaştır)")
    args = ayristirici.parse_args()

    servisler = dict(SERVISLER)
    if args.tumu:
        servisler.update(AGIR_SERVISLER)

    if not args.ozet:
        CIKTI.mkdir(parents=True, exist_ok=True)

    genel_toplam = genel_ic = 0
    print(f"{'servis':<22}{'uc':>5}{'internal':>10}")
    print("-" * 37)
    for ad, yol in servisler.items():
        s = sema(yol)
        toplam, ic = uc_sayisi(s)
        genel_toplam += toplam
        genel_ic += ic
        if not args.ozet:
            (CIKTI / f"{ad}.json").write_text(
                json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(f"{ad:<22}{toplam:>5}{ic:>10}")
    print("-" * 37)
    print(f"{'TOPLAM':<22}{genel_toplam:>5}{genel_ic:>10}")
    print(f"disariya acik: {genel_toplam - genel_ic}")
    if not args.ozet:
        print(f"\nyazildi -> {CIKTI}")


if __name__ == "__main__":
    main()
