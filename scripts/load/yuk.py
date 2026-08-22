"""
HTTP yük testi (#40) — p50/p95/p99 ve cache A/B.

NEDEN k6 DEĞİL: k6 ayrı bir ikili dosya kurulumu ister; bu makinede yok ve ölçümü
kurulum beklemeye bağlamak, ölçümün hiç yapılmamasıyla biter. httpx + asyncio zaten
projenin bağımlılığı — senaryo tekrar çalıştırılabilir ve bağımlılıksız kalıyor.
(Gerçek bir üretim ölçümünde k6 tercih edilir: daha doğru zamanlama, dağıtık üretim.)

ÖLÇÜM ZEMİNİ (raporda mutlaka yazılır):
  · Gateway üzerinden (:8080) — servis portuna doğrudan vurmak gerçek yolu ölçmez
    ve rate-limit katmanını atlar.
  · Veri hacmi `scripts.load.seed` ile üretilir; boş DB'de ölçüm anlamsızdır.
  · NGINX rate-limit AÇIK (genel 10r/s burst 20) → 429'lar AYRI raporlanır, hata
    sayılmaz. Sınırı kaldırıp unutmak üretim ayarını sessizce zayıflatırdı.

Kullanım:
    python -m scripts.load.yuk                      # varsayılan senaryo
    python -m scripts.load.yuk --vu 50 --sure 20
    python -m scripts.load.yuk --uc nearby
"""

import argparse
import asyncio
import os
import statistics
import sys
import time
import uuid

import httpx

sys.path.insert(0, os.getcwd())
from shared.config import BaseConfig          # noqa: E402
from shared.jwt_utils import create_access_token   # noqa: E402

GATEWAY = os.getenv("GATEWAY_URL", "http://localhost:8080")
LAT, LNG = 39.9208, 32.8541


def token() -> str:
    return create_access_token(str(uuid.uuid4()), "user", BaseConfig)


# Olculecek uclar. Hepsi OKUMA: yazma yolu event uretir ve olcumu kirletir
# (kuyruk derinligi ayrica olculuyor).
UCLAR = {
    "curated": "/business-api/businesses/curated?kind=top_rated&limit=10",
    "nearby": f"/business-api/nearby?lat={LAT}&lng={LNG}&radius=5000&limit=20",
    "cities": "/geo/cities",
    "search": "/business-api/businesses/search?q=isletme&limit=20",
}


async def _vu(client: httpx.AsyncClient, yol: str, hdr: dict, bitis: float,
              sureler: list, kodlar: dict) -> None:
    while time.perf_counter() < bitis:
        t0 = time.perf_counter()
        try:
            r = await client.get(yol, headers=hdr)
            kod = r.status_code
        except Exception:
            kod = 0
        sureler.append((time.perf_counter() - t0) * 1000)
        kodlar[kod] = kodlar.get(kod, 0) + 1


def yuzdelik(v: list, p: float) -> float:
    if not v:
        return 0.0
    s = sorted(v)
    k = min(int(len(s) * p), len(s) - 1)
    return s[k]


async def kos(uc: str, vu: int, sure: int) -> dict:
    yol = UCLAR[uc]
    hdr = {"Authorization": f"Bearer {token()}"}
    sureler: list = []
    kodlar: dict = {}

    limits = httpx.Limits(max_connections=vu * 2, max_keepalive_connections=vu)
    async with httpx.AsyncClient(base_url=GATEWAY, timeout=30, limits=limits) as c:
        # Isinma: ilk istek cache'i doldurur; onu olcume katmak yaniltirdi.
        await c.get(yol, headers=hdr)
        bitis = time.perf_counter() + sure
        t0 = time.perf_counter()
        await asyncio.gather(*[_vu(c, yol, hdr, bitis, sureler, kodlar) for _ in range(vu)])
        gecen = time.perf_counter() - t0

    basarili = kodlar.get(200, 0)
    limitlenen = kodlar.get(503, 0) + kodlar.get(429, 0)
    hatali = sum(n for k, n in kodlar.items() if k not in (200, 429, 503))
    return {
        "uc": uc, "vu": vu, "istek": len(sureler),
        "rps": round(len(sureler) / gecen, 1),
        "p50": round(yuzdelik(sureler, 0.50), 1),
        "p95": round(yuzdelik(sureler, 0.95), 1),
        "p99": round(yuzdelik(sureler, 0.99), 1),
        "ort": round(statistics.mean(sureler), 1) if sureler else 0,
        "basarili": basarili, "limitlenen": limitlenen, "hatali": hatali,
    }


def tablo(satirlar: list[dict]) -> None:
    bas = f"{'uc':<10}{'VU':>4}{'istek':>7}{'rps':>8}{'p50':>8}{'p95':>8}{'p99':>8}{'429/503':>9}{'hata':>6}"
    print(bas)
    print("-" * len(bas))
    for s in satirlar:
        print(f"{s['uc']:<10}{s['vu']:>4}{s['istek']:>7}{s['rps']:>8}"
              f"{s['p50']:>8}{s['p95']:>8}{s['p99']:>8}{s['limitlenen']:>9}{s['hatali']:>6}")


async def main_async(a) -> int:
    if a.uc == "hepsi":
        sonuc = []
        for uc in UCLAR:
            print(f"  ... {uc}")
            sonuc.append(await kos(uc, a.vu, a.sure))
            await asyncio.sleep(1)   # rate-limit penceresi soluklansin
        tablo(sonuc)
    else:
        tablo([await kos(a.uc, a.vu, a.sure)])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Yuk testi (#40)")
    ap.add_argument("--uc", default="hepsi", choices=[*UCLAR, "hepsi"])
    ap.add_argument("--vu", type=int, default=20, help="esszamanli kullanici")
    ap.add_argument("--sure", type=int, default=10, help="saniye")
    a = ap.parse_args()
    print(f"Zemin: {GATEWAY} · {a.vu} VU · {a.sure} sn\n")
    return asyncio.run(main_async(a))


if __name__ == "__main__":
    sys.exit(main())
