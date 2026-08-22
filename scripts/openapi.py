"""
OpenAPI şemalarını dosyaya döker (#F5).

    python -m scripts.openapi              # docs/openapi/<servis>.json
    python -m scripts.openapi --ozet       # yalnızca uç sayılarını yazdır
    python -m scripts.openapi --birlesik   # + docs/openapi/lezzetkapisi.json (#43)

NEDEN DOSYAYA:
  Teslim dokümanının bir parçası "hangi uçlar var" sorusunun cevabıdır. Servis ayakta
  değilken de bu cevabın elde olması gerekiyor (rapor yazarken 8 servisi ayağa
  kaldırmak zorunda kalmamak için). Şema uygulamadan ÜRETİLİR, elle yazılmaz —
  yani kodla asla tutarsız kalamaz.

#43 — `--birlesik` ile TEK birleşik şema üretilir (`docs/openapi/lezzetkapisi.json`)
ve gateway `/docs` altında Swagger olarak sunulur. Yollar GATEWAY ÖNEKLERİYLE yazılır
(mobilin gördüğü adres neyse doküman da onu göstermeli), internal uçlar ELENİR —
gateway onları zaten 404'lüyor, dokümanın da sızdırmaması gerekir.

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


# --- #43: birleşik şema ------------------------------------------------------

# Her servisin gateway'deki öneki. Buradaki eşleşme `gateway/nginx.conf`'taki
# location bloklarıyla AYNI olmalı — ayrılırlarsa doküman yalan söyler.
# (Servis kendi router'ında zaten bu öneki taşıyor; burada yalnızca DOĞRULUYORUZ.)
GATEWAY_ONEK = {
    "auth": "/auth",
    "user": "/user-api",
    "business": "/business-api",
    "menu": "/menu-api",
    "media": "/media",
    "chatbot": "/chatbot",
    "nlp": "/nlp",
    "food-classification": "/food-classification",
}


def _internal_mi(yol: str) -> bool:
    """Gateway'in `^/[^/]+/internal(/|$)` regex'iyle aynı kural."""
    return "/internal/" in yol or yol.endswith("/internal")


def _gizli_mi(yol: str) -> bool:
    """Gateway'in dışarıya KAPATTIĞI her şey. Doküman gerçeği yansıtmalı: burada
    görünen bir uç dışarıdan çağrılabiliyor olmalı.

    health/ready K8s probe'ları içindir; nginx `^/(health|ready)$` ile 404'lüyor.
    Dokümanda dursaydı "çağırdım, 404 aldım" diyen ilk kişi haklı olurdu."""
    if _internal_mi(yol):
        return True
    son = yol.rstrip("/").rsplit("/", 1)[-1]
    return son in ("health", "ready")


def birlesik_sema(semalar: dict[str, dict]) -> dict:
    """Servis şemalarını TEK OpenAPI belgesinde birleştirir.

    NEDEN ELLE BİRLEŞTİRME (gateway'de dinamik toplama yerine): nginx bir Python
    uygulaması değil; şemaları çalışma zamanında toplayıp birleştirmesi için araya
    yeni bir servis koymak gerekirdi. Statik dosya üretmek hem ücretsiz hem de
    servisler ayakta olmadan da doküman elde tutuyor.

    ÇAKIŞMA: iki servis aynı bileşen adını (ör. `CommentOut`) kullanıyor ve şemaları
    FARKLI. Ad çakışması sessizce yanlış dokümana yol açardı → bileşenler servis adıyla
    öneklenir (`business_CommentOut`) ve $ref'ler buna göre yeniden yazılır.
    """
    birlesik = {
        "openapi": "3.1.0",
        "info": {
            "title": "Lezzet Kapısı v2 — Birleşik API",
            "version": "2.0.0",
            "description": (
                "Tüm mikroservislerin DIŞA AÇIK uçları, API Gateway üzerinden "
                "erişildiği adreslerle. Servisler-arası (internal) uçlar bu belgede "
                "YER ALMAZ: gateway onları dışarıya kapatıyor, doküman da sızdırmamalı."
            ),
        },
        "servers": [{"url": "http://localhost:8080", "description": "API Gateway"}],
        "paths": {},
        "components": {"schemas": {}},
        "tags": [],
    }

    for servis, sema_ in semalar.items():
        onek = GATEWAY_ONEK.get(servis, f"/{servis}")
        bilesenler = sema_.get("components", {}).get("schemas", {})

        def yeniden_yaz(dugum):
            """$ref'leri servis öneki ile yeniden adlandırır (özyinelemeli)."""
            if isinstance(dugum, dict):
                yeni = {}
                for k, v in dugum.items():
                    if k == "$ref" and isinstance(v, str) and v.startswith("#/components/schemas/"):
                        ad = v.rsplit("/", 1)[-1]
                        yeni[k] = f"#/components/schemas/{servis}_{ad}"
                    else:
                        yeni[k] = yeniden_yaz(v)
                return yeni
            if isinstance(dugum, list):
                return [yeniden_yaz(x) for x in dugum]
            return dugum

        for ad, tanim in bilesenler.items():
            birlesik["components"]["schemas"][f"{servis}_{ad}"] = yeniden_yaz(tanim)

        for yol, metotlar in sema_.get("paths", {}).items():
            if _gizli_mi(yol):
                continue          # #43 ölçütü: gateway'in kapattığı uç dokümanda GÖRÜNMEZ
            # Servis router'ı öneki zaten taşıyorsa tekrar ekleme.
            tam = yol if yol.startswith(onek) else f"{onek}{yol}"
            islenmis = yeniden_yaz(metotlar)
            for metot in islenmis.values():
                if isinstance(metot, dict):
                    metot["tags"] = [servis]
            birlesik["paths"][tam] = islenmis

        birlesik["tags"].append({"name": servis})

    return birlesik


def main() -> None:
    ayristirici = argparse.ArgumentParser(description="OpenAPI şemalarını üret")
    ayristirici.add_argument("--ozet", action="store_true", help="dosya yazma, yalnızca say")
    ayristirici.add_argument("--tumu", action="store_true",
                             help="NLP ve YOLO'yu da dahil et (model yükler, yavaştır)")
    ayristirici.add_argument("--birlesik", action="store_true",
                             help="#43 — tek birleşik şema da üret (gateway /docs için)")
    args = ayristirici.parse_args()

    servisler = dict(SERVISLER)
    if args.tumu:
        servisler.update(AGIR_SERVISLER)

    if not args.ozet:
        CIKTI.mkdir(parents=True, exist_ok=True)

    genel_toplam = genel_ic = 0
    toplanan: dict[str, dict] = {}
    print(f"{'servis':<22}{'uc':>5}{'internal':>10}")
    print("-" * 37)
    for ad, yol in servisler.items():
        s = sema(yol)
        toplanan[ad] = s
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
    if args.birlesik:
        b = birlesik_sema(toplanan)
        hedef = CIKTI / "lezzetkapisi.json"
        CIKTI.mkdir(parents=True, exist_ok=True)
        hedef.write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nbirlesik sema: {len(b['paths'])} yol -> {hedef}")

    if not args.ozet:
        print(f"\nyazildi -> {CIKTI}")


if __name__ == "__main__":
    main()
