"""
Yedekleme / geri yükleme (#45) — `pg_dump` sarmalayıcısı.

NEDEN VAR: "veri kaybında ne yapıyorsun?" sorusunun cevabı. Yedek ALMAK tek başına
sayılmaz — GERİ YÜKLEME denenmiş olmalı. Bu betik ikisini de yapıyor ve `--dogrula`
ile döngüyü kapatıyor: yedek al → boş DB'ye geri yükle → satır sayılarını karşılaştır.

NEDEN pg_dump (dosya sistemi kopyası değil): dört veritabanı TEK Postgres örneğinde
ama MANTIKSAL olarak ayrı (database-per-service). `pg_dump` her birini bağımsız
yedeklemeye ve bağımsız geri yüklemeye izin veriyor — tek bir servisin verisini
kurtarmak diğerlerini durdurmayı gerektirmiyor.

NEDEN --format=custom: sıkıştırılmış, paralel geri yüklenebilir ve seçici
(`pg_restore -t tablo`). Düz SQL dosyası bunların hiçbirini vermiyor.

Kullanım (proje kökünden, compose ayaktayken):
    python -m scripts.yedek                    # dört DB'yi yedekle
    python -m scripts.yedek --liste            # mevcut yedekleri göster
    python -m scripts.yedek --geri-yukle <klasor> --db business_db
    python -m scripts.yedek --dogrula          # yedek al + geri yükle + KARŞILAŞTIR
"""

import argparse
import datetime
import pathlib
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parent.parent
YEDEK_KOK = KOK / "backups"

# Yedeklenen dort veritabani. chatbot_ro AYRI BIR DB DEGIL — ayni verilere salt okunur
# erisimi olan bir ROL; yedeklenecek bir seyi yok.
VERITABANLARI = ("auth_db", "user_db", "business_db", "menu_db")

# Konteyner adi: yedek HOST'tan degil KONTEYNERDEN aliniyor. Sebep: pg_dump surumu
# sunucu surumuyle uyumlu olmali ve host'ta Postgres kurulu olmayabilir.
PG_KONTEYNER = "lezzet-postgres"
PG_KULLANICI = "lezzet"


def _docker(*args: str, girdi: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, input=girdi)


def yedekle() -> pathlib.Path:
    """Dört DB'yi tek klasöre yedekler. Klasör adı zaman damgası."""
    damga = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    hedef = YEDEK_KOK / damga
    hedef.mkdir(parents=True, exist_ok=True)

    for db in VERITABANLARI:
        print(f"  {db} yedekleniyor...", end=" ", flush=True)
        sonuc = _docker(
            "exec", PG_KONTEYNER,
            "pg_dump", "-U", PG_KULLANICI, "-d", db, "--format=custom", "--no-owner",
        )
        if sonuc.returncode != 0:
            print("HATA")
            print(sonuc.stderr.decode(errors="replace")[:400])
            raise SystemExit(2)
        dosya = hedef / f"{db}.dump"
        dosya.write_bytes(sonuc.stdout)
        print(f"{dosya.stat().st_size / 1024:.0f} KB")

    print(f"\nYedek: {hedef}")
    return hedef


def geri_yukle(klasor: pathlib.Path, db: str, hedef_db: str | None = None) -> None:
    """Bir DB'yi yedekten geri yükler.

    ⚠️ --clean --if-exists: hedefteki mevcut nesneleri ONCE SILER. Silmeseydi
    "zaten var" hatalarıyla YARIM bir geri yükleme olurdu — yarım geri yükleme,
    hiç geri yüklememekten tehlikelidir (veri var sanılır)."""
    dosya = klasor / f"{db}.dump"
    if not dosya.exists():
        print(f"HATA: {dosya} yok")
        raise SystemExit(2)

    hedef = hedef_db or db
    print(f"  {dosya.name} -> {hedef} ...", end=" ", flush=True)
    sonuc = _docker(
        "exec", "-i", PG_KONTEYNER,
        "pg_restore", "-U", PG_KULLANICI, "-d", hedef,
        "--clean", "--if-exists", "--no-owner",
        girdi=dosya.read_bytes(),
    )
    # pg_restore, --clean ile "olmayan nesneyi silemedim" uyarilari verir; bunlar
    # HATA DEGIL. Gercek hatayi ayirt etmek icin cikti kontrol ediliyor.
    hata = sonuc.stderr.decode(errors="replace")
    ciddi = [s for s in hata.splitlines()
             if "error" in s.lower() and "does not exist" not in s.lower()]
    if ciddi:
        print("HATA")
        print("\n".join(ciddi[:10]))
        raise SystemExit(2)
    print("tamam")


def _satir_sayilari(db: str) -> dict:
    """Kullanici tablolarindaki GERCEK satir sayilari.

    ⚠️ pg_stat_user_tables KULLANILMIYOR (ilk denemede kullanildi ve yanilti):
    n_live_tup TAHMINI bir degerdir, ANALYZE calismadan guncellenmez. Kaynak DB'de
    hic ANALYZE calismamissa 'cities' 0 gorunuyordu, geri yuklenen kopyada 81 —
    yedek dogru calistigi halde "4 tabloda fark var" diye YANLIS ALARM verdi.

    Simdi her tablo icin gercek count(*) aliniyor: yavas ama DOGRU, ve zaten
    yalnizca dogrulama sirasinda calisiyor."""
    sql = """
        SELECT table_name,
               (xpath('/row/c/text()',
                      query_to_xml(format('SELECT count(*) AS c FROM %I.%I',
                                          table_schema, table_name),
                                   false, true, '')))[1]::text::bigint AS n
          FROM information_schema.tables
         WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
         ORDER BY table_name
    """
    sonuc = _docker("exec", PG_KONTEYNER, "psql", "-U", PG_KULLANICI, "-d", db,
                    "-tAF,", "-c", sql)
    # spatial_ref_sys PostGIS'in KENDI referans tablosu (8500 satir), uzanti
    # kuruldugunda gelir — bizim verimiz degil, karsilastirmaya girmez.
    haric = {"spatial_ref_sys", "geography_columns", "geometry_columns"}
    kayit = {}
    for satir in sonuc.stdout.decode(errors="replace").splitlines():
        if "," in satir:
            ad, sayi = satir.rsplit(",", 1)
            ad = ad.strip()
            if ad and ad not in haric and sayi.strip().isdigit():
                kayit[ad] = int(sayi)
    return kayit


def dogrula() -> int:
    """#45'in BITTI SAYILMA OLCUTU: yedek al -> BOS bir DB'ye geri yukle -> KARSILASTIR.

    Yedek almak tek basina sayilmaz; geri yuklemenin CALISTIGI gosterilmeli.
    Uretim DB'sine dokunulmuyor: gecici bir '<db>_restore_test' veritabani aciliyor,
    test bitince siliniyor."""
    print("1) Yedek aliniyor")
    klasor = yedekle()

    db = "business_db"          # en karmasik sema (PostGIS, 12+ tablo)
    test_db = "restore_test_db"
    print(f"\n2) Bos veritabani: {test_db}")
    _docker("exec", PG_KONTEYNER, "psql", "-U", PG_KULLANICI, "-d", "postgres",
            "-c", f"DROP DATABASE IF EXISTS {test_db}")
    olustur = _docker("exec", PG_KONTEYNER, "psql", "-U", PG_KULLANICI, "-d", "postgres",
                      "-c", f"CREATE DATABASE {test_db}")
    if olustur.returncode != 0:
        print(olustur.stderr.decode(errors="replace")[:300])
        return 2
    # PostGIS: business_db geography kullaniyor, uzanti olmadan geri yukleme patlar.
    _docker("exec", PG_KONTEYNER, "psql", "-U", PG_KULLANICI, "-d", test_db,
            "-c", "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pgcrypto")

    print(f"\n3) {db} -> {test_db} geri yukleniyor")
    geri_yukle(klasor, db, hedef_db=test_db)

    print("\n4) Karsilastirma")
    kaynak = _satir_sayilari(db)
    hedef = _satir_sayilari(test_db)

    print(f"    {'tablo':<32}{'kaynak':>8}{'geri yuklenen':>15}")
    print("    " + "-" * 55)
    fark = 0
    for tablo in sorted(set(kaynak) | set(hedef)):
        k, h = kaynak.get(tablo, 0), hedef.get(tablo, 0)
        isaret = "" if k == h else "  <-- FARKLI"
        if k != h:
            fark += 1
        print(f"    {tablo:<32}{k:>8}{h:>15}{isaret}")

    print(f"\n5) Temizlik: {test_db} siliniyor")
    _docker("exec", PG_KONTEYNER, "psql", "-U", PG_KULLANICI, "-d", "postgres",
            "-c", f"DROP DATABASE IF EXISTS {test_db}")

    if fark:
        print(f"\nSONUC: {fark} tabloda fark var — geri yukleme DOGRULANMADI")
        return 1
    print(f"\nSONUC: {len(kaynak)} tablonun satir sayilari AYNI. Geri yukleme dogrulandi.")
    return 0


def listele() -> None:
    if not YEDEK_KOK.exists():
        print("Henuz yedek yok.")
        return
    for klasor in sorted(YEDEK_KOK.iterdir(), reverse=True):
        if klasor.is_dir():
            toplam = sum(f.stat().st_size for f in klasor.glob("*.dump"))
            print(f"  {klasor.name}   {len(list(klasor.glob('*.dump')))} dosya   "
                  f"{toplam / 1024 / 1024:.1f} MB")


def main() -> int:
    ap = argparse.ArgumentParser(description="Yedekleme / geri yukleme (#45)")
    ap.add_argument("--liste", action="store_true")
    ap.add_argument("--geri-yukle", metavar="KLASOR")
    ap.add_argument("--db", default="business_db")
    ap.add_argument("--dogrula", action="store_true",
                    help="Yedek al + bos DB'ye geri yukle + satir sayilarini karsilastir")
    a = ap.parse_args()

    if a.liste:
        listele()
    elif a.dogrula:
        return dogrula()
    elif a.geri_yukle:
        geri_yukle(pathlib.Path(a.geri_yukle), a.db)
    else:
        yedekle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
