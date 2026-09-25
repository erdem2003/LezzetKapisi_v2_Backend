"""
Uzak (bulut) Postgres'e migration uygular — dbmate'in yaptığı işin taşınabilir hâli.

NEDEN VAR: compose'da `dbmate` konteyneri bu işi yapıyor (docker-compose.yaml
`migrate` servisi). Bulut dağıtımında Docker çalıştırmadan, tek komutla aynı
`.sql` dosyalarını uygulamak gerekiyor.

dbmate ile UYUMLU davranır:
  - dosyalar ada göre (zaman damgası) sıralanır,
  - `-- migrate:up` ile `-- migrate:down` arasındaki bölüm çalıştırılır,
  - uygulananlar `schema_migrations(version)` tablosuna yazılır,
  - zaten yazılmış sürüm ATLANIR (tekrar çalıştırmak güvenlidir).

Kullanım (proje kökünden):
    python -m scripts.uzak_migration --dsn "postgresql://..." --servis auth
    python -m scripts.uzak_migration --dsn "postgresql://..." --servis auth --sema auth

--sema verilirse şema yoksa oluşturulur ve migration'lar o şemaya uygulanır
(tek veritabanı, şema başına servis — ücretsiz bulut planı kısıtı).
"""

import argparse
import asyncio
import re
import sys
from pathlib import Path

import asyncpg

KOK = Path(__file__).resolve().parent.parent
SERVISLER = ("auth", "user", "business", "menu", "message")


def _up_bolumu(metin: str) -> str:
    """dbmate dosyasından yalnızca `-- migrate:up` bölümünü döndürür."""
    up = re.split(r"^--\s*migrate:up\s*$", metin, flags=re.M)
    govde = up[1] if len(up) > 1 else metin
    return re.split(r"^--\s*migrate:down\s*$", govde, flags=re.M)[0].strip()


async def uygula(dsn: str, servis: str, sema: str | None) -> int:
    klasor = KOK / "services" / servis / "migrations"
    dosyalar = sorted(p for p in klasor.glob("*.sql"))
    if not dosyalar:
        print(f"[{servis}] migration bulunamadi: {klasor}", file=sys.stderr)
        return 1

    conn = await asyncpg.connect(dsn)
    try:
        # Uzantilar HER ZAMAN public'e kurulur. Sema kipinde bu onemli: migration
        # icindeki `CREATE EXTENSION` o anki search_path'in ILK semasina kurardi
        # (ornegin postgis business semasina), her servis kendi kopyasini isterdi.
        for uzanti in ("pgcrypto", "postgis"):
            try:
                await conn.execute(f"CREATE EXTENSION IF NOT EXISTS {uzanti} SCHEMA public")
            except Exception as e:  # postgis her veritabaninda gerekmez
                print(f"[{servis}] uzanti kurulamadi ({uzanti}): {e}", file=sys.stderr)

        if sema:
            await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{sema}"')
            # public da yolda kalir: PostGIS fonksiyonlari orada.
            await conn.execute(f'SET search_path TO "{sema}", public')

        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version varchar(255) PRIMARY KEY)"
        )
        uygulanan = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}

        yeni = 0
        for dosya in dosyalar:
            surum = dosya.name.split("_", 1)[0]
            if surum in uygulanan:
                print(f"[{servis}] atlandi (zaten uygulanmis): {dosya.name}")
                continue

            sql = _up_bolumu(dosya.read_text(encoding="utf-8"))
            if not sql:
                print(f"[{servis}] bos migrate:up, atlandi: {dosya.name}")
                continue

            # Tek transaction: dosya ya tamamen uygulanir ya hic.
            async with conn.transaction():
                if sema:
                    await conn.execute(f'SET LOCAL search_path TO "{sema}", public')
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES ($1)", surum
                )
            print(f"[{servis}] uygulandi: {dosya.name}")
            yeni += 1

        # Son kontrol: kayitli surum sayisi dosya sayisini tutmali. Betik yarida
        # kesilirse (zaman asimi, ag kopmasi) bu satir sessiz kalmaz — canli ortamda
        # eksik migration "column does not exist" olarak cok daha gec fark edilirdi.
        kayitli = await conn.fetchval("SELECT count(*) FROM schema_migrations")
        if kayitli != len(dosyalar):
            print(f"[{servis}] UYARI: kayitli={kayitli} dosya={len(dosyalar)} — EKSIK migration var",
                  file=sys.stderr)
            return 1

        print(f"[{servis}] bitti. yeni={yeni} toplam={len(dosyalar)}")
        return 0
    finally:
        await conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Uzak Postgres'e migration uygular")
    ap.add_argument("--dsn", required=True, help="postgresql://kullanici:sifre@host/db?sslmode=require")
    ap.add_argument("--servis", required=True, choices=SERVISLER)
    ap.add_argument("--sema", default=None, help="verilirse migration'lar bu semaya uygulanir")
    a = ap.parse_args()
    return asyncio.run(uygula(a.dsn, a.servis, a.sema))


if __name__ == "__main__":
    raise SystemExit(main())
