"""
Worker / kuyruk ölçümü (#40) — mimarinin kendini ispatladığı yer.

ÖLÇÜLEN İKİ İDDİA:
  1. "Event-driven worker'lar bağımsız ölçeklenir" → replika ×2 yapınca boşalma
     süresi yaklaşık yarıya inmeli. İnmiyorsa darboğaz worker değil, çağırdığı
     `internal/recompute-stats` ucudur — bunu da ayrıca söylemek gerekir.
  2. "Her worker YALNIZCA kendi stream'ini okur" → test boyunca `stream:mail` ve
     `stream:comment` uzunluğu DEĞİŞMEMELİ. İzolasyonun sayısal kanıtı budur.

    python -m scripts.load.kuyruk --adet 1000
"""

import argparse
import os
import subprocess
import sys
import time

import redis

sys.path.insert(0, os.getcwd())
from shared.config import BaseConfig                      # noqa: E402
from shared.event_bus import (                            # noqa: E402
    SOURCE_BUSINESS,
    STREAM_COMMENT,
    STREAM_MAIL,
    STREAM_STAR,
)

PG = ["docker", "exec", "lezzet-postgres", "psql", "-U", "lezzet", "-d", "business_db",
      "-tAc"]


def hedef_idler(adet: int) -> list[str]:
    """Gercek isletme id'leri — uydurma id ile worker 404 alir, olcum kirlenir."""
    cikti = subprocess.run(
        PG + [f"SELECT business_id FROM businesses ORDER BY created_at LIMIT {adet}"],
        capture_output=True, text=True,
    ).stdout
    return [s.strip() for s in cikti.splitlines() if s.strip()]


def bekleyen(r: redis.Redis, stream: str, grup: str) -> int:
    """Gruba ait TOPLAM islenmemis is = lag + pending.

    ⚠️ YALNIZCA `pending` BAKMAK YANLIS: pending "okundu ama ACK'lenmedi" demektir.
    XADD'den hemen sonra worker henuz okumadigi icin pending = 0 olur ve olcum
    "kuyruk bosaldi" sanip aninda biterdi (ilk denemede tam da bu oldu: 1000 event
    2.2 sn'de "islendi" gorundu). `lag` ise "gruba hic teslim edilmemis" sayisidir;
    ikisinin TOPLAMI gercek is yukunu verir."""
    try:
        for g in r.xinfo_groups(stream):
            if g["name"] == grup:
                lag = g.get("lag")
                return int(g.get("pending", 0)) + int(lag if lag is not None else 0)
    except Exception:
        pass
    return 0


def olc(r: redis.Redis, adet: int, idler: list[str]) -> float:
    """adet kadar event birak, kuyruk bosalana kadar bekle, gecen sureyi don."""
    # Baslangic: bekleyen is kalmasin
    baslangic_pending = bekleyen(r, STREAM_STAR, "cg-rating")
    if baslangic_pending:
        print(f"  (uyari: {baslangic_pending} bekleyen is var, sonuc etkilenebilir)")

    boru = r.pipeline()
    for i in range(adet):
        boru.xadd(STREAM_STAR, {"source": SOURCE_BUSINESS, "target_id": idler[i % len(idler)]})
    boru.execute()

    t0 = time.perf_counter()
    son_degisim = t0
    onceki = adet
    while True:
        kalan = bekleyen(r, STREAM_STAR, "cg-rating")
        if kalan == 0:
            break
        if kalan != onceki:
            onceki, son_degisim = kalan, time.perf_counter()
        if time.perf_counter() - son_degisim > 60:
            print(f"  ! 60 sn ilerleme yok, {kalan} is takildi — olcum kesildi")
            break
        time.sleep(0.2)
    return time.perf_counter() - t0


def zemin_sifirla(r: redis.Redis) -> None:
    """Stream'i ve consumer group'u temizler.

    ⚠️ ŞART: replika sayisi degistiginde kapatilan worker'in PEL'inde (pending entries
    list) okunmus ama ACK'lenmemis isler KALIR. Bunlar ancak XAUTOCLAIM ile, gecikme
    suresi dolduktan sonra devralinir — bir sonraki olcume 60+ sn gecikme olarak
    sizar ve "1 replika 72 sn, 2 replika 3 sn (21x!)" gibi INANILMAZ sonuclar uretir.
    Olcum zemini her koşumda ayni olmali."""
    try:
        r.xgroup_destroy(STREAM_STAR, "cg-rating")
    except Exception:
        pass
    try:
        r.delete(STREAM_STAR)
    except Exception:
        pass


def replika_ayarla(sayi: int) -> None:
    """Worker'lari YENIDEN OLUSTURUR (restart degil): grup uyeligi sifirdan kurulsun."""
    subprocess.run(
        ["docker", "compose", "up", "-d", "--force-recreate",
         "--scale", f"rating-worker={sayi}", "rating-worker"],
        capture_output=True, text=True,
    )
    time.sleep(8)   # worker'lar acilsin ve consumer group'a katilsin


def main() -> int:
    ap = argparse.ArgumentParser(description="Kuyruk olcumu (#40)")
    ap.add_argument("--adet", type=int, default=1000)
    a = ap.parse_args()

    r = redis.from_url(BaseConfig.redis_queue_url, decode_responses=True)
    idler = hedef_idler(200)
    if not idler:
        print("HATA: isletme bulunamadi. Once `python -m scripts.load.seed`.")
        return 2
    print(f"{len(idler)} gercek hedef id, {a.adet} event\n")

    # IZOLASYON: digerlerinin uzunlugunu once ol
    once = {s: r.xlen(s) for s in (STREAM_MAIL, STREAM_COMMENT)}

    sonuc = {}
    for replika in (1, 2):
        print(f"--- rating-worker replika = {replika} ---")
        zemin_sifirla(r)          # onceki koşumun PEL artigi kalmasin
        replika_ayarla(replika)
        sure = olc(r, a.adet, idler)
        sonuc[replika] = sure
        print(f"  {a.adet} event {sure:.1f} sn -> {a.adet / sure:.0f} event/sn\n")

    sonra = {s: r.xlen(s) for s in (STREAM_MAIL, STREAM_COMMENT)}
    replika_ayarla(1)   # zemini geri al

    print("=" * 52)
    print(f"{'replika':<10}{'sure (sn)':>12}{'event/sn':>12}{'hizlanma':>12}")
    print("-" * 52)
    for k, v in sonuc.items():
        hiz = sonuc[1] / v if v else 0
        print(f"{k:<10}{v:>12.1f}{a.adet / v:>12.0f}{hiz:>11.2f}x")
    print("=" * 52)

    print("\nSTREAM IZOLASYONU (degismemeliydi):")
    for s in (STREAM_MAIL, STREAM_COMMENT):
        durum = "DEGISMEDI (dogru)" if once[s] == sonra[s] else f"DEGISTI {once[s]} -> {sonra[s]}"
        print(f"  {s:<18} {durum}")
    r.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
