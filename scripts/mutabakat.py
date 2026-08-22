"""
Mutabakat taraması (#42) — event-driven akışın GÜVENLİK AĞI.

NEDEN VAR: `DURUM.md` §2.1'de transactional outbox analiz edilip **gerekmediğine**
karar verildi. Gerekçe: yıldız akışı idempotent recompute ile kendini onarıyor, mail
akışı zaten fail-fast 503. Ama "gerekmiyor" demek "hiçbir şey yapmıyoruz" demek değil —
seçilen alternatif buydu ve **seçtiğin çözümü yazmamış olmak** zayıf noktadır.

NE YAPAR: bir yazma başarılı olup event'i kuyruğa bırakılamamışsa (Redis o an
erişilemez, publish best-effort olduğu için işlem yine de tamamlanıyor), o kayıt
sessizce yarım kalır. Bu tarama öyle kayıtları bulup event'lerini YENİDEN bırakır.

    classified = false + 10 dakikadan eski  →  yorum sınıflandırılmamış kalmış
    business_stats/menu_stats güncellenmemiş →  ortalama eski kalmış

⚠️ BU BİR CRONJOB DEĞİLDİR ve olmamalıdır. Olay yolu hâlâ event-driven; bu yalnızca
elle (ya da CI'da haftada bir) çalıştırılan bir ağ. v1'in 5 dakikada bir tüm koleksiyonu
tarayan cronjob'una geri dönmüyoruz: burada tarama **yalnızca yarım kalmışları** okur,
tümünü değil (kısmi indeks: WHERE classified = false).

ÇİFT SAYMAZ: NLP yazma yolu `classified = false` koşuluyla idempotent
(`businesses_repo.write_labels`), rating yolu sıfırdan yeniden hesap. Aynı event iki
kez teslim edilse de sonuç değişmez — bu tarama da o garantiye yaslanıyor.

Kullanım (proje kökünden):
    python -m scripts.mutabakat              # yalnız RAPOR (hiçbir şey yayınlamaz)
    python -m scripts.mutabakat --uygula     # eksik event'leri yeniden bırak
    python -m scripts.mutabakat --dakika 30  # eşiği değiştir (varsayılan 10)
"""

import argparse
import asyncio
import os
import sys

import asyncpg
import redis

from shared.config import BaseConfig
from shared.event_bus import SOURCE_BUSINESS, SOURCE_MENU, STREAM_COMMENT, STREAM_STAR

# Varsayilan esik: 10 dakika. Daha kisa olsaydi HALEN ISLENMEKTE olan isleri
# "yarim kalmis" sanip gereksiz yere yeniden yayinlardik (zararsiz ama gurultulu).
VARSAYILAN_DAKIKA = 10


async def _siniflandirilmamis_yorumlar(dsn: str, tablo: str, id_kolon: str,
                                       hedef_kolon: str, dakika: int) -> list[dict]:
    """classified=false kalmis ve esikten eski yorumlar.

    Kismi indeks (WHERE classified = false) sayesinde tum tabloyu TARAMAZ."""
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            f"""
            SELECT {id_kolon} AS comment_id, {hedef_kolon} AS target_id, comment
              FROM {tablo}
             WHERE classified = false
               AND created_at < now() - make_interval(mins => $1)
             ORDER BY created_at
             LIMIT 500
            """,
            dakika,
        )
        return [dict(r) for r in rows]
    finally:
        await conn.close()


async def _bayat_istatistikler(dsn: str, stat_tablo: str, oy_tablo: str,
                               id_kolon: str, dakika: int) -> list[str]:
    """Oy tablosunda hareket var ama stats guncellenmemis kayitlar.

    "Bayat" olcusu: en son oyun updated_at'i, stats.updated_at'ten YENI. Rating Worker
    calisti ise stats her zaman daha yenidir; degilse event dusmus demektir."""
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            f"""
            SELECT s.{id_kolon}::text AS hedef
              FROM {stat_tablo} s
              JOIN (SELECT {id_kolon}, max(updated_at) AS son_oy
                      FROM {oy_tablo} GROUP BY {id_kolon}) o
                ON o.{id_kolon} = s.{id_kolon}
             WHERE o.son_oy > s.updated_at
               AND o.son_oy < now() - make_interval(mins => $1)
             LIMIT 500
            """,
            dakika,
        )
        return [r["hedef"] for r in rows]
    finally:
        await conn.close()


def _yayinla(r: redis.Redis, stream: str, alanlar: dict) -> None:
    r.xadd(stream, {k: str(v) for k, v in alanlar.items()})


async def tara(dakika: int, uygula: bool) -> int:
    cfg = BaseConfig
    business_dsn = os.getenv("BUSINESS_DB_URL")
    menu_dsn = os.getenv("MENU_DB_URL")
    if not business_dsn or not menu_dsn:
        print("HATA: BUSINESS_DB_URL / MENU_DB_URL tanimli degil.")
        return 2

    r = redis.from_url(cfg.redis_queue_url, decode_responses=True) if uygula else None

    toplam = 0

    # --- 1) Siniflandirilmamis yorumlar (NLP event'i dusmus) ---
    for etiket, dsn, tablo, id_k, hedef_k, kaynak in (
        ("business", business_dsn, "business_comments", "comment_id", "business_id", SOURCE_BUSINESS),
        ("menu", menu_dsn, "menu_comments", "comment_id", "menu_id", SOURCE_MENU),
    ):
        eksik = await _siniflandirilmamis_yorumlar(dsn, tablo, id_k, hedef_k, dakika)
        toplam += len(eksik)
        print(f"[{etiket}] siniflandirilmamis yorum: {len(eksik)}")
        if uygula:
            for y in eksik:
                _yayinla(r, STREAM_COMMENT, {
                    "source": kaynak,
                    "target_id": str(y["target_id"]),
                    "comment_id": str(y["comment_id"]),
                    "text": y["comment"],
                })
            if eksik:
                print(f"        -> {len(eksik)} adet stream:comment'e yeniden birakildi")

    # --- 2) Bayat istatistikler (rating event'i dusmus) ---
    for etiket, dsn, stat_t, oy_t, id_k, kaynak in (
        ("business", business_dsn, "business_stats", "business_stars", "business_id", SOURCE_BUSINESS),
        ("menu", menu_dsn, "menu_stats", "menu_stars", "menu_id", SOURCE_MENU),
    ):
        bayat = await _bayat_istatistikler(dsn, stat_t, oy_t, id_k, dakika)
        toplam += len(bayat)
        print(f"[{etiket}] bayat istatistik: {len(bayat)}")
        if uygula:
            for hedef in bayat:
                _yayinla(r, STREAM_STAR, {"source": kaynak, "target_id": hedef})
            if bayat:
                print(f"        -> {len(bayat)} adet stream:star'a yeniden birakildi")

    if r is not None:
        r.close()

    print()
    if toplam == 0:
        print("Mutabakat tamam: yarim kalmis kayit yok.")
    elif uygula:
        print(f"{toplam} kayit icin event yeniden birakildi. Worker'lar isleyecek.")
    else:
        print(f"{toplam} kayit yarim kalmis. Duzeltmek icin: --uygula")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Mutabakat taramasi (#42)")
    ap.add_argument("--uygula", action="store_true",
                    help="Eksik event'leri yeniden birak (varsayilan: yalniz rapor)")
    ap.add_argument("--dakika", type=int, default=VARSAYILAN_DAKIKA,
                    help=f"Bu kadar dakikadan eski kayitlara bak (varsayilan {VARSAYILAN_DAKIKA})")
    a = ap.parse_args(argv)
    return asyncio.run(tara(a.dakika, a.uygula))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
