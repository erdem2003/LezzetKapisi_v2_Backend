"""
Test veritabanlarına migration uygular — dbmate'e ihtiyaç duymadan.

NEDEN: Testler GERÇEK şema üzerinde çalışmalı (sahte tablo değil), ama üretim
veritabanına dokunmamalı. Bu yüzden her servis için ayrı `*_test_db` açılır ve
`services/<servis>/migrations/*.sql` dosyaları oraya uygulanır.

dbmate formatı:
    -- migrate:up
    CREATE TABLE ...        ← ÇALIŞTIRILAN kısım
    -- migrate:down
    DROP TABLE ...          ← testte kullanılmaz

Dosyalar isim sırasına göre (zaman damgalı önek) uygulanır — dbmate'in yaptığının aynısı.
"""

from pathlib import Path

# tests/ klasörünün bir üstü = proje kökü
ROOT = Path(__file__).resolve().parent.parent

UP = "-- migrate:up"
DOWN = "-- migrate:down"


def up_sql(path: Path) -> str:
    """Bir migration dosyasının yalnızca 'up' bloğunu döner."""
    text = path.read_text(encoding="utf-8")
    if UP not in text:
        raise ValueError(f"{path.name}: '{UP}' bloğu yok (dbmate formatı bekleniyor)")
    body = text.split(UP, 1)[1]
    return body.split(DOWN, 1)[0] if DOWN in body else body


def migration_files(service: str) -> list[Path]:
    """Servisin migration dosyaları, isim (= zaman damgası) sırasına göre."""
    return sorted((ROOT / "services" / service / "migrations").glob("*.sql"))


async def apply(conn, service: str) -> int:
    """Servisin TÜM migration'larını sırayla uygular. Uygulanan dosya sayısını döner.

    asyncpg parametresiz execute() çoklu ifadeyi tek seferde çalıştırabilir,
    bu yüzden dosyayı ifadelere bölmeye gerek yok.
    """
    files = migration_files(service)
    for f in files:
        await conn.execute(up_sql(f))
    return len(files)
