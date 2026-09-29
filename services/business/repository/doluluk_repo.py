"""
Faz 10 — anlık doluluk, salon (masa/koltuk), çalışanlar. Ham SQL (asyncpg).

Tasarım notları:
  - Sayaçlar atomik UPDATE ile değişir (greatest(0, ...)): iki çalışan aynı anda "çıktı"
    derse sayaç eksiye düşmez, kaybolan güncelleme olmaz.
  - Gün sıfırlama cronjob'suz: her okuma/yazma önce `_gun_sifirla` çağırır; İstanbul
    tarihi değiştiyse sayaçlar ve unutulmuş dolu masalar sıfırlanır.
  - `hesapla` saf fonksiyondur (DB'siz birim testli): oran, kapasite, bekleme tahmini.
"""

import math
from datetime import datetime, timedelta, timezone
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_BUGUN = "(now() AT TIME ZONE 'Europe/Istanbul')::date"
ESKI_DK = 45                 # bu kadar dakikadır kayıt yoksa veri "eski"
VARSAYILAN_KALMA_DK = 45     # öğrenilecek veri yokken masa başı kalma süresi
VARSAYILAN_GRUP = 2.0        # dolu masa yokken ortalama grup büyüklüğü
MASA_SINIRI = 100
_MASA = ("masa_id, alan_id, ad, koltuk, x, y, genislik, derinlik, yon, sekil, oturma, manzarali, "
         "durum, dolu_koltuk, durum_degisti_at")

SAYAC_ETKISI = {             # tur → (sütun, yön)
    "giris": ("iceride", 1),
    "cikis": ("iceride", -1),
    "kuyruk_ekle": ("kuyruk", 1),
    "kuyruk_cikar": ("kuyruk", -1),
    "siparis": (None, 0),
}
# Oranı düşürebilen olaylar → "sakinleşince haber ver" kontrolü bunlarda yapılır.
AZALTAN = {"cikis", "kuyruk_cikar", "masa_bos", "masa_temizleniyor"}


# ---------------------------------------------------------------------------
# Saf hesap
# ---------------------------------------------------------------------------
def hesapla(anlik: dict, masalar: list[dict], ort_kalma_dk: float | None,
            simdi: datetime | None = None) -> dict:
    """Oran, kapasite, kuyruk ve tahmini bekleme.

    Oran: masa düzeni varsa Σ dolu_koltuk / Σ koltuk (en doğru kaynak), yoksa
    iceride / kapasite_elle; ikisi de yoksa None ("işletme henüz kapasite girmedi").

    Bekleme: kuyruk kişi sayısıdır; ortalama grup büyüklüğüyle gruba çevrilir. Boş masa
    kadar grup hemen oturur; kalanlar için her masa ortalama `kalma/masa_sayısı` dakikada
    bir boşalır → bekleme ≈ bekleyen_grup × kalma / masa_sayısı.
    """
    simdi = simdi or datetime.now(timezone.utc)
    masa_n = len(masalar)
    koltuk = sum(m["koltuk"] for m in masalar)
    dolu = sum(m["dolu_koltuk"] for m in masalar)
    dolu_masa = sum(1 for m in masalar if m["durum"] == "dolu")
    bos_masa = sum(1 for m in masalar if m["durum"] == "bos")

    if masa_n:
        # Sayaç ("müşteri geldi +2") kişiyi masaya atamadan artırır; ekranda "iceride / kapasite"
        # gösterilirken oranı yalnız dolu koltuktan hesaplamak "2/51 kişi · %0" çelişkisi
        # doğuruyordu. Oran, gösterilen kişi sayısıyla aynı kaynaktan: max(sayaç, dolu koltuk).
        kapasite, oran = koltuk, min(1.0, max(anlik["iceride"], dolu) / koltuk)
    elif anlik.get("kapasite_elle"):
        kapasite = anlik["kapasite_elle"]
        oran = min(1.0, anlik["iceride"] / kapasite)
    else:
        kapasite, oran = None, None

    kuyruk = anlik["kuyruk"]
    kalma = ort_kalma_dk or VARSAYILAN_KALMA_DK
    if kuyruk == 0:
        bekleme = 0
    else:
        grup = max(1.0, dolu / dolu_masa) if dolu_masa else VARSAYILAN_GRUP
        kuyruk_grup = math.ceil(kuyruk / grup)
        bekleyen = max(0, kuyruk_grup - bos_masa) if masa_n else kuyruk_grup
        bolen = masa_n if masa_n else max(1, (kapasite or 8) // 4)
        bekleme = math.ceil(bekleyen * kalma / bolen) if bekleyen else 0

    g = anlik.get("guncellendi_at")
    return {
        "oran": round(oran, 3) if oran is not None else None,
        "iceride": max(anlik["iceride"], dolu),
        "kapasite": kapasite,
        "kuyruk": kuyruk,
        "tahmini_bekleme_dk": bekleme,
        "tahmin_kaynagi": "gecmis" if ort_kalma_dk else "varsayilan",
        "masa_sayisi": masa_n,
        "bos_masa": bos_masa,
        "guncellendi_at": g,
        "eski_mi": g is None or simdi - g > timedelta(minutes=ESKI_DK),
    }


# ---------------------------------------------------------------------------
# Günlük sıfırlama + okuma
# ---------------------------------------------------------------------------
async def _gun_sifirla(db: DB, bid: UUID) -> None:
    await db.execute("INSERT INTO doluluk_anlik (business_id) VALUES ($1) ON CONFLICT DO NOTHING", bid)
    await db.execute(
        f"UPDATE doluluk_anlik SET iceride = 0, kuyruk = 0, gun = {_BUGUN} "
        f"WHERE business_id = $1 AND gun <> {_BUGUN}", bid)
    # Gece unutulan dolu/rezerve masalar ertesi gün boş başlar.
    await db.execute(
        f"UPDATE salon_masalar SET durum = 'bos', dolu_koltuk = 0, durum_degisti_at = now() "
        f"WHERE business_id = $1 AND durum <> 'bos' "
        f"AND (durum_degisti_at AT TIME ZONE 'Europe/Istanbul')::date < {_BUGUN}", bid)


async def isletme_var_mi(db: DB, bid: UUID) -> bool:
    return await db.fetchval("SELECT true FROM businesses WHERE business_id = $1", bid) is True


async def masalar(db: DB, bid: UUID) -> list[dict]:
    rows = await db.fetch(
        "SELECT masa_id, alan_id, ad, koltuk, x, y, genislik, derinlik, yon, sekil, oturma, manzarali, durum, dolu_koltuk, durum_degisti_at "
        "FROM salon_masalar WHERE business_id = $1 ORDER BY y, x", bid)
    return [dict(r) for r in rows]


async def ort_kalma_dk(db: DB, bid: UUID) -> float | None:
    """Son 7 günde masa dolu→boş sürelerinin medyanı (5-300 dk dışı gürültü sayılır)."""
    v = await db.fetchval(
        """
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY sure_dk)
          FROM doluluk_olaylari
         WHERE business_id = $1 AND tur = 'masa_bos' AND sure_dk BETWEEN 5 AND 300
           AND created_at > now() - interval '7 days'
        """, bid)
    return float(v) if v is not None else None


async def durum(db: DB, bid: UUID) -> dict:
    await _gun_sifirla(db, bid)
    anlik = dict(await db.fetchrow(
        "SELECT iceride, kuyruk, kapasite_elle, guncellendi_at FROM doluluk_anlik WHERE business_id = $1", bid))
    m = await masalar(db, bid)
    # Faz 11: yaklaşan onaylı rezervasyonun boş masası salonda "rezerve" görünür (yazma yok).
    from services.business.repository.rezervasyon_repo import rezerve_masalar
    rez = await rezerve_masalar(db, bid)
    for x in m:
        if x["masa_id"] in rez and x["durum"] == "bos":
            x["durum"] = "rezerve"
            x["rezerve_saat"] = rez[x["masa_id"]]["baslangic"]
    kalma = await ort_kalma_dk(db, bid)
    sonuc = hesapla(anlik, m, kalma)
    sonuc["kapasite_elle"] = anlik["kapasite_elle"]
    sonuc["masalar"] = m
    # Kat/bölüm başına oran ve boş masa: kullanıcı "2. katta yer var" görsün.
    sonuc["alanlar"] = []
    for a in await alanlar(db, bid):
        am = [x for x in m if x["alan_id"] == a["alan_id"]]
        # Alan oranı YALNIZ o alanın masalarından: toplam sayaç kişisi hangi katta bilinmez.
        h = hesapla({**anlik, "iceride": 0, "kuyruk": 0, "kapasite_elle": None}, am, kalma) if am else None
        sonuc["alanlar"].append({**a, "oran": h["oran"] if h else None, "masa_sayisi": len(am),
                                 "bos_masa": h["bos_masa"] if h else 0,
                                 "bos_koltuk": sum(x["koltuk"] - x["dolu_koltuk"] for x in am if x["durum"] in ("bos", "dolu"))})
    sonuc["manzarali_bos_masa"] = sum(1 for x in m if x["manzarali"] and x["durum"] == "bos")
    return sonuc


async def rozetler(db: DB, ids: list[UUID]) -> dict[str, dict]:
    """Liste/yakındakiler için hafif özet (sıfırlama yapmaz: yalnız bugünün verisi sayılır)."""
    if not ids:
        return {}
    rows = await db.fetch(
        f"""
        SELECT a.business_id,
               CASE WHEN a.gun = {_BUGUN} THEN a.iceride ELSE 0 END AS iceride,
               CASE WHEN a.gun = {_BUGUN} THEN a.kuyruk ELSE 0 END AS kuyruk,
               a.kapasite_elle, a.guncellendi_at,
               m.koltuk, m.dolu
          FROM doluluk_anlik a
          LEFT JOIN (SELECT business_id, sum(koltuk) AS koltuk,
                            sum(dolu_koltuk) FILTER (WHERE (durum_degisti_at AT TIME ZONE 'Europe/Istanbul')::date = {_BUGUN}) AS dolu
                       FROM salon_masalar WHERE business_id = ANY($1::uuid[]) GROUP BY business_id) m
            USING (business_id)
         WHERE a.business_id = ANY($1::uuid[])
        """, ids)
    simdi = datetime.now(timezone.utc)
    cikti = {}
    for r in rows:
        if r["koltuk"]:
            oran = min(1.0, max(r["iceride"], r["dolu"] or 0) / r["koltuk"])
        elif r["kapasite_elle"]:
            oran = min(1.0, r["iceride"] / r["kapasite_elle"])
        else:
            continue
        g = r["guncellendi_at"]
        cikti[str(r["business_id"])] = {
            "oran": round(oran, 3), "kuyruk": r["kuyruk"],
            "eski_mi": g is None or simdi - g > timedelta(minutes=ESKI_DK),
        }
    return cikti


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
async def olay_ekle(db: asyncpg.Connection, bid: UUID, yapan: UUID, tur: str, adet: int) -> None:
    await _gun_sifirla(db, bid)
    sutun, yon = SAYAC_ETKISI[tur]
    if sutun:
        await db.execute(
            f"UPDATE doluluk_anlik SET {sutun} = least(5000, greatest(0, {sutun} + $2)), "
            f"guncellendi_at = now() WHERE business_id = $1", bid, yon * adet)
    else:
        await db.execute("UPDATE doluluk_anlik SET guncellendi_at = now() WHERE business_id = $1", bid)
    await db.execute(
        "INSERT INTO doluluk_olaylari (business_id, yapan_id, tur, adet) VALUES ($1, $2, $3, $4)",
        bid, yapan, tur, adet)
    # Saklama sınırı: 90 gün (tembel, yazma yolunda; cronjob yok).
    await db.execute(
        "DELETE FROM doluluk_olaylari WHERE business_id = $1 AND created_at < now() - interval '90 days'", bid)


async def geri_al(db: asyncpg.Connection, bid: UUID, yapan: UUID) -> str | None:
    """Bu kişinin son 5 dk'daki son SAYAÇ kaydını siler ve sayaca tersini uygular (yanlış
    dokunuş için). Masa olayları geri alınmaz (masa durumu zaten tek dokunuşla düzeltilir).
    Geri alınan olay türünü döner; yoksa None."""
    await _gun_sifirla(db, bid)
    r = await db.fetchrow(
        """
        DELETE FROM doluluk_olaylari WHERE olay_id = (
            SELECT olay_id FROM doluluk_olaylari
             WHERE business_id = $1 AND yapan_id = $2
               AND tur IN ('giris', 'cikis', 'siparis', 'kuyruk_ekle', 'kuyruk_cikar')
               AND created_at > now() - interval '5 minutes'
             ORDER BY olay_id DESC LIMIT 1)
        RETURNING tur, adet
        """, bid, yapan)
    if r is None:
        return None
    sutun, yon = SAYAC_ETKISI[r["tur"]]
    if sutun:
        await db.execute(
            f"UPDATE doluluk_anlik SET {sutun} = least(5000, greatest(0, {sutun} - $2)), "
            f"guncellendi_at = now() WHERE business_id = $1", bid, yon * r["adet"])
    return r["tur"]


async def kapasite_ayarla(db: DB, bid: UUID, kapasite: int | None) -> None:
    await _gun_sifirla(db, bid)
    await db.execute("UPDATE doluluk_anlik SET kapasite_elle = $2 WHERE business_id = $1", bid, kapasite)


def kaplama(m: dict) -> tuple[int, int, int, int]:
    """Masanın ızgarada kapladığı dikdörtgen (x, y, en, boy); 90/270'te en ile boy yer değiştirir."""
    en, boy = (m["derinlik"], m["genislik"]) if m["yon"] in (90, 270) else (m["genislik"], m["derinlik"])
    return m["x"], m["y"], en, boy


def cakisiyor_mu(a: dict, b: dict) -> bool:
    ax, ay, aw, ah = kaplama(a)
    bx, by, bw, bh = kaplama(b)
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


class YerlesimHatasi(ValueError):
    """Masa alan dışına taşıyor ya da başka masayla çakışıyor (mesaj kullanıcıya gösterilir)."""


async def _yerlesim_dogrula(conn: asyncpg.Connection, bid: UUID, masa: dict, haric: UUID | None) -> None:
    """Alan satırını kilitler (aynı alana eşzamanlı iki yerleşim yarışmasın), sınır + çakışma bakar."""
    alan = await conn.fetchrow(
        "SELECT genislik, derinlik FROM salon_alanlari WHERE business_id = $1 AND alan_id = $2 FOR UPDATE",
        bid, masa["alan_id"])
    if alan is None:
        raise LookupError("alan")
    x, y, en, boy = kaplama(masa)
    if x + en > alan["genislik"] or y + boy > alan["derinlik"]:
        raise YerlesimHatasi(f"Masa alanın dışına taşıyor (alan {alan['genislik']}×{alan['derinlik']}).")
    digerleri = await conn.fetch(
        "SELECT masa_id, ad, x, y, genislik, derinlik, yon FROM salon_masalar "
        "WHERE alan_id = $1 AND ($2::uuid IS NULL OR masa_id <> $2)", masa["alan_id"], haric)
    for d in digerleri:
        if cakisiyor_mu(masa, dict(d)):
            raise YerlesimHatasi(f"{d['ad']} masasıyla çakışıyor.")


async def masa_ekle(db: asyncpg.Pool, bid: UUID, veri: dict) -> dict:
    """LookupError: alan yok · YerlesimHatasi: sınır/çakışma · ValueError: masa sınırı."""
    async with db.acquire() as conn, conn.transaction():
        await _yerlesim_dogrula(conn, bid, veri, None)
        if await conn.fetchval("SELECT count(*) FROM salon_masalar WHERE business_id = $1", bid) >= MASA_SINIRI:
            raise ValueError("masa sınırı")
        r = await conn.fetchrow(
            f"""
            INSERT INTO salon_masalar (business_id, alan_id, ad, koltuk, x, y, genislik, derinlik, yon,
                                       sekil, oturma, manzarali)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
            RETURNING {_MASA}
            """, bid, veri["alan_id"], veri["ad"], veri["koltuk"], veri["x"], veri["y"], veri["genislik"],
            veri["derinlik"], veri["yon"], veri["sekil"], veri["oturma"], veri["manzarali"])
    return dict(r)


async def masa_guncelle(db: asyncpg.Pool, bid: UUID, masa_id: UUID, veri: dict) -> dict | None:
    """Düzen alanları; konum/boyut/yön/alan değişirse yerleşim yeniden doğrulanır. Koltuk
    azaltılırsa dolu koltuk yeni sayıya kırpılır (ve 0'a inerse masa boşalır)."""
    degisen = {k: v for k, v in veri.items() if v is not None}
    async with db.acquire() as conn, conn.transaction():
        eski = await conn.fetchrow(
            f"SELECT {_MASA} FROM salon_masalar WHERE business_id = $1 AND masa_id = $2 FOR UPDATE", bid, masa_id)
        if eski is None:
            return None
        yeni = {**dict(eski), **degisen}
        if degisen.keys() & {"alan_id", "x", "y", "genislik", "derinlik", "yon"}:
            await _yerlesim_dogrula(conn, bid, yeni, masa_id)
        if not degisen:
            return dict(eski)
        sira = list(degisen)
        set_ = ", ".join(f"{k} = ${i + 3}" for i, k in enumerate(sira))
        if "koltuk" in degisen:
            i = sira.index("koltuk") + 3
            set_ += (f", dolu_koltuk = least(dolu_koltuk, ${i}), "
                     f"durum = CASE WHEN durum = 'dolu' AND least(dolu_koltuk, ${i}) = 0 THEN 'bos' ELSE durum END")
        r = await conn.fetchrow(
            f"UPDATE salon_masalar SET {set_} WHERE business_id = $1 AND masa_id = $2 RETURNING {_MASA}",
            bid, masa_id, *[degisen[k] for k in sira])
    return dict(r)


async def masa_sil(db: DB, bid: UUID, masa_id: UUID) -> bool:
    return await db.fetchval(
        "DELETE FROM salon_masalar WHERE business_id = $1 AND masa_id = $2 RETURNING true", bid, masa_id) is True


async def masa_durum(db: asyncpg.Connection, bid: UUID, masa_id: UUID, yapan: UUID,
                     yeni: str, dolu_koltuk: int) -> dict | None:
    """Durum değişimi + olay. Dolu → (boş|temizleniyor) geçişinde kalma süresi kaydedilir
    (akıllı bekleme bunu öğrenir). Dolu değilse dolu_koltuk 0'a zorlanır."""
    await _gun_sifirla(db, bid)
    eski = await db.fetchrow(
        "SELECT koltuk, durum, durum_degisti_at FROM salon_masalar "
        "WHERE business_id = $1 AND masa_id = $2 FOR UPDATE", bid, masa_id)
    if eski is None:
        return None
    if yeni == "dolu":
        dolu_koltuk = max(1, min(dolu_koltuk or eski["koltuk"], eski["koltuk"]))
    else:
        dolu_koltuk = 0
    degisti = yeni != eski["durum"]
    r = await db.fetchrow(
        """
        UPDATE salon_masalar
           SET durum = $3, dolu_koltuk = $4,
               durum_degisti_at = CASE WHEN $5 THEN now() ELSE durum_degisti_at END
         WHERE business_id = $1 AND masa_id = $2
        RETURNING masa_id, alan_id, ad, koltuk, x, y, genislik, derinlik, yon, sekil, oturma, manzarali, durum, dolu_koltuk, durum_degisti_at
        """, bid, masa_id, yeni, dolu_koltuk, degisti)
    sure = None
    if degisti and eski["durum"] == "dolu":
        sure = int((datetime.now(timezone.utc) - eski["durum_degisti_at"]).total_seconds() // 60)
    if degisti:
        await db.execute(
            "INSERT INTO doluluk_olaylari (business_id, yapan_id, tur, adet, masa_id, sure_dk) "
            "VALUES ($1, $2, $3, $4, $5, $6)", bid, yapan, f"masa_{yeni}", dolu_koltuk, masa_id, sure)
    await db.execute("UPDATE doluluk_anlik SET guncellendi_at = now() WHERE business_id = $1", bid)
    return dict(r)


# ---------------------------------------------------------------------------
# Alanlar (kat / bölüm)
# ---------------------------------------------------------------------------
ALAN_SINIRI = 10
_ALAN = "alan_id, ad, tur, sira, ortam, manzara, genislik, derinlik"


async def alanlar(db: DB, bid: UUID) -> list[dict]:
    return [dict(r) for r in await db.fetch(
        f"SELECT {_ALAN} FROM salon_alanlari WHERE business_id = $1 ORDER BY sira, ad", bid)]


async def alan_isletmenin_mi(db: DB, bid: UUID, alan_id: UUID) -> bool:
    return await db.fetchval(
        "SELECT true FROM salon_alanlari WHERE business_id = $1 AND alan_id = $2", bid, alan_id) is True


async def alan_ekle(db: DB, bid: UUID, veri: dict) -> dict | None:
    """Aynı adlı alan varsa None; sınır aşılırsa ValueError."""
    if await db.fetchval("SELECT count(*) FROM salon_alanlari WHERE business_id = $1", bid) >= ALAN_SINIRI:
        raise ValueError("alan sınırı")
    try:
        r = await db.fetchrow(
            f"INSERT INTO salon_alanlari (business_id, ad, tur, sira, ortam, manzara, genislik, derinlik) "
            f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING {_ALAN}",
            bid, veri["ad"], veri["tur"], veri["sira"], veri["ortam"], veri["manzara"],
            veri["genislik"], veri["derinlik"])
    except asyncpg.UniqueViolationError:
        return None
    return dict(r)


async def alan_guncelle(db: DB, bid: UUID, alan_id: UUID, veri: dict) -> dict | None:
    alan = {k: v for k, v in veri.items() if v is not None}
    if not alan:
        r = await db.fetchrow(f"SELECT {_ALAN} FROM salon_alanlari WHERE business_id = $1 AND alan_id = $2", bid, alan_id)
        return dict(r) if r else None
    if alan.keys() & {"genislik", "derinlik"}:
        # Küçültme: içindeki masalar yeni sınıra sığmalı.
        mevcut = await db.fetchrow("SELECT genislik, derinlik FROM salon_alanlari WHERE business_id = $1 AND alan_id = $2",
                                   bid, alan_id)
        if mevcut is None:
            return None
        g, d = alan.get("genislik", mevcut["genislik"]), alan.get("derinlik", mevcut["derinlik"])
        for m in await db.fetch("SELECT ad, x, y, genislik, derinlik, yon FROM salon_masalar WHERE alan_id = $1", alan_id):
            x, y, en, boy = kaplama(dict(m))
            if x + en > g or y + boy > d:
                raise YerlesimHatasi(f"{m['ad']} masası yeni sınırın dışında kalıyor; önce masayı taşı.")
    sira = list(alan)
    set_ = ", ".join(f"{k} = ${i + 3}" for i, k in enumerate(sira))
    try:
        r = await db.fetchrow(
            f"UPDATE salon_alanlari SET {set_} WHERE business_id = $1 AND alan_id = $2 RETURNING {_ALAN}",
            bid, alan_id, *[alan[k] for k in sira])
    except asyncpg.UniqueViolationError:
        raise ValueError("ad kullanılıyor")
    return dict(r) if r else None


async def alan_sil(db: DB, bid: UUID, alan_id: UUID) -> bool:
    """Masası olan alan silinmez (FK) → ValueError."""
    try:
        return await db.fetchval(
            "DELETE FROM salon_alanlari WHERE business_id = $1 AND alan_id = $2 RETURNING true", bid, alan_id) is True
    except asyncpg.ForeignKeyViolationError:
        raise ValueError("alanda masa var")


async def manzaralar(db: DB, ids: list[UUID]) -> dict[str, list[str]]:
    """İşletme → manzara listesi (keşif rozeti ve filtresi)."""
    if not ids:
        return {}
    rows = await db.fetch(
        "SELECT business_id, array_agg(DISTINCT manzara ORDER BY manzara) AS m FROM salon_alanlari "
        "WHERE business_id = ANY($1::uuid[]) AND manzara <> 'yok' GROUP BY business_id", ids)
    return {str(r["business_id"]): list(r["m"]) for r in rows}


# ---------------------------------------------------------------------------
# Yazma sonrası yan etkiler: popüler saat örneği, sakinleşince haber ver
# ---------------------------------------------------------------------------
async def saatlik_ornek(db: DB, bid: UUID, oran: float) -> None:
    await db.execute(
        f"""
        INSERT INTO doluluk_saatlik (business_id, dow, hour, toplam_oran, ornek, gun_sayisi, son_gun)
        VALUES ($1, extract(isodow FROM now() AT TIME ZONE 'Europe/Istanbul'),
                extract(hour FROM now() AT TIME ZONE 'Europe/Istanbul'), $2, 1, 1, {_BUGUN})
        ON CONFLICT (business_id, dow, hour) DO UPDATE SET
            toplam_oran = doluluk_saatlik.toplam_oran + EXCLUDED.toplam_oran,
            ornek = doluluk_saatlik.ornek + 1,
            gun_sayisi = doluluk_saatlik.gun_sayisi
                         + CASE WHEN doluluk_saatlik.son_gun IS DISTINCT FROM EXCLUDED.son_gun THEN 1 ELSE 0 END,
            son_gun = EXCLUDED.son_gun
        """, bid, oran)


async def gercek_populer_saatler(db: DB, bid: UUID, en_az_gun: int = 7) -> list[dict] | None:
    """Yeterli örnek (≥ en_az_gun farklı gün) varsa saat başına ortalama doluluk 0-100; yoksa None."""
    rows = await db.fetch(
        "SELECT dow, hour, toplam_oran / ornek AS ort, gun_sayisi FROM doluluk_saatlik "
        "WHERE business_id = $1 ORDER BY dow, hour", bid)
    if not rows or max(r["gun_sayisi"] for r in rows) < en_az_gun:
        return None
    return [{"dow": r["dow"], "hour": r["hour"], "yogunluk": round(r["ort"] * 100)} for r in rows]


async def abone_ol(db: DB, bid: UUID, uid: UUID, esik: float) -> None:
    await db.execute(
        "INSERT INTO doluluk_abonelik (business_id, user_id, esik) VALUES ($1, $2, $3) "
        "ON CONFLICT (business_id, user_id) DO UPDATE SET esik = EXCLUDED.esik, created_at = now()",
        bid, uid, esik)


async def abonelikten_cik(db: DB, bid: UUID, uid: UUID) -> None:
    await db.execute("DELETE FROM doluluk_abonelik WHERE business_id = $1 AND user_id = $2", bid, uid)


async def abone_mi(db: DB, bid: UUID, uid: UUID) -> bool:
    return await db.fetchval(
        "SELECT true FROM doluluk_abonelik WHERE business_id = $1 AND user_id = $2 "
        "AND created_at > now() - interval '3 hours'", bid, uid) is True


async def tetiklenen_aboneler(db: DB, bid: UUID, oran: float, kuyruk: int) -> list[UUID]:
    """Eşiğin altına inildiyse (ve kuyruk yoksa) aboneleri silip döner; 3 saati geçenler de silinir."""
    await db.execute(
        "DELETE FROM doluluk_abonelik WHERE business_id = $1 AND created_at < now() - interval '3 hours'", bid)
    if kuyruk > 0:
        return []
    rows = await db.fetch(
        "DELETE FROM doluluk_abonelik WHERE business_id = $1 AND esik > $2 RETURNING user_id", bid, oran)
    return [r["user_id"] for r in rows]


# ---------------------------------------------------------------------------
# Rapor
# ---------------------------------------------------------------------------
async def rapor(db: DB, bid: UUID, gun) -> dict:
    """Bir günün (İstanbul) özeti."""
    kosul = "business_id = $1 AND (created_at AT TIME ZONE 'Europe/Istanbul')::date = $2"
    toplam = await db.fetchrow(
        f"""
        SELECT coalesce(sum(adet) FILTER (WHERE tur = 'giris'), 0)       AS giris,
               coalesce(sum(adet) FILTER (WHERE tur = 'cikis'), 0)       AS cikis,
               coalesce(sum(adet) FILTER (WHERE tur = 'siparis'), 0)     AS siparis,
               coalesce(sum(adet) FILTER (WHERE tur = 'kuyruk_ekle'), 0) AS kuyruga_giren,
               count(*) FILTER (WHERE tur = 'masa_dolu')                 AS masa_acilis,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY sure_dk)
                   FILTER (WHERE tur = 'masa_bos' AND sure_dk BETWEEN 5 AND 300) AS ort_kalma_dk
          FROM doluluk_olaylari WHERE {kosul}
        """, bid, gun)
    saatler = await db.fetch(
        f"""
        SELECT extract(hour FROM created_at AT TIME ZONE 'Europe/Istanbul')::int AS saat,
               coalesce(sum(adet) FILTER (WHERE tur = 'giris'), 0) AS giris,
               coalesce(sum(adet) FILTER (WHERE tur = 'siparis'), 0) AS siparis
          FROM doluluk_olaylari WHERE {kosul} GROUP BY 1 ORDER BY 1
        """, bid, gun)
    kisiler = await db.fetch(
        f"SELECT yapan_id, count(*) AS kayit FROM doluluk_olaylari WHERE {kosul} "
        "GROUP BY yapan_id ORDER BY kayit DESC", bid, gun)
    t = dict(toplam)
    en_yogun = max(saatler, key=lambda r: r["giris"], default=None)
    return {
        **{k: int(v) for k, v in t.items() if k != "ort_kalma_dk"},
        "ort_kalma_dk": round(t["ort_kalma_dk"]) if t["ort_kalma_dk"] is not None else None,
        "en_yogun_saat": en_yogun["saat"] if en_yogun and en_yogun["giris"] > 0 else None,
        "saatlik": [dict(r) for r in saatler],
        "kisi_bazinda": [{"yapan_id": str(r["yapan_id"]), "kayit": r["kayit"]} for r in kisiler],
    }


# ---------------------------------------------------------------------------
# Çalışanlar
# ---------------------------------------------------------------------------
async def calisan_ekle(db: DB, calisan_id: UUID, bid: UUID, ad: str, email: str, yetkiler: list[str]) -> dict:
    r = await db.fetchrow(
        "INSERT INTO calisanlar (calisan_id, business_id, ad, email, yetkiler) VALUES ($1, $2, $3, $4, $5) "
        "RETURNING calisan_id, ad, email, yetkiler, created_at", calisan_id, bid, ad, email, yetkiler)
    return dict(r)


async def calisanlar(db: DB, bid: UUID) -> list[dict]:
    return [dict(r) for r in await db.fetch(
        "SELECT calisan_id, ad, email, yetkiler, created_at FROM calisanlar "
        "WHERE business_id = $1 ORDER BY created_at", bid)]


async def calisan(db: DB, calisan_id: UUID) -> dict | None:
    r = await db.fetchrow(
        "SELECT calisan_id, business_id, ad, email, yetkiler, created_at FROM calisanlar WHERE calisan_id = $1",
        calisan_id)
    return dict(r) if r else None


async def calisan_guncelle(db: DB, bid: UUID, calisan_id: UUID, ad: str | None, yetkiler: list[str] | None) -> dict | None:
    r = await db.fetchrow(
        "UPDATE calisanlar SET ad = coalesce($3, ad), yetkiler = coalesce($4, yetkiler) "
        "WHERE business_id = $1 AND calisan_id = $2 RETURNING calisan_id, ad, email, yetkiler, created_at",
        bid, calisan_id, ad, yetkiler)
    return dict(r) if r else None


async def calisan_sil(db: DB, bid: UUID, calisan_id: UUID) -> bool:
    return await db.fetchval(
        "DELETE FROM calisanlar WHERE business_id = $1 AND calisan_id = $2 RETURNING true", bid, calisan_id) is True


async def calisan_adlari(db: DB, bid: UUID) -> dict[str, str]:
    return {str(r["calisan_id"]): r["ad"] for r in await db.fetch(
        "SELECT calisan_id, ad FROM calisanlar WHERE business_id = $1", bid)}
