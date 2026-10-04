"""
Faz 12 — "Nerede yesek?" grup kararı (hafiza/faz12.md).

- `kazanan_sec` saf fonksiyon: en çok onay; eşitlikte puanı yüksek; o da eşitse önce eklenen.
- Kurallar (arkadaşlık, sınırlar) router'da `friends_repo` ile; burada sayı/durum kuralları.
- Tembel kapanma: süresi geçmiş açık karar okunurken/oylanırken kapanır (zamanlayıcının yedeği).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

UYE_MIN, UYE_MAX = 2, 8          # kuran dahil
ADAY_MIN, ADAY_MAX = 2, 6
ACIK_SINIR = 3                   # bir kişinin aynı anda kurabileceği açık karar
SURE_MIN, SURE_MAX = 30, 1440    # oylama süresi (dk)


class KararHata(Exception):
    def __init__(self, kod: int, mesaj: str):
        super().__init__(mesaj)
        self.kod, self.mesaj = kod, mesaj


def kazanan_sec(adaylar: list[dict], puanlar: dict) -> UUID | None:
    """adaylar: [{business_id, onay, created_at}] · puanlar: business_id(str) → float|None."""
    if not adaylar:
        return None
    sirali = sorted(adaylar, key=lambda a: (-a["onay"], -(puanlar.get(str(a["business_id"])) or 0.0),
                                            a["created_at"]))
    return sirali[0]["business_id"]


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
async def uye_mi(db: DB, karar_id: UUID, user_id: UUID) -> bool:
    return await db.fetchval("SELECT true FROM karar_uyeler WHERE karar_id = $1 AND user_id = $2",
                             karar_id, user_id) is True


async def karar_satiri(db: DB, karar_id: UUID) -> dict | None:
    r = await db.fetchrow("SELECT * FROM kararlar WHERE karar_id = $1", karar_id)
    return dict(r) if r else None


async def ayrinti(db: DB, karar_id: UUID, ben: UUID) -> dict | None:
    k = await karar_satiri(db, karar_id)
    if k is None:
        return None
    uyeler = [dict(r) for r in await db.fetch(
        "SELECT user_id, oy_verdi_at FROM karar_uyeler WHERE karar_id = $1 ORDER BY user_id = $2 DESC, user_id",
        karar_id, k["kuran_id"])]
    adaylar = [dict(r) for r in await db.fetch(
        """
        SELECT a.business_id, a.ekleyen_id, a.created_at,
               count(o.user_id)::int AS onay,
               coalesce(array_agg(o.user_id) FILTER (WHERE o.user_id IS NOT NULL), '{}') AS onaylayanlar,
               bool_or(o.user_id = $2) IS TRUE AS benim_onayim
          FROM karar_adaylar a
          LEFT JOIN karar_oylar o USING (karar_id, business_id)
         WHERE a.karar_id = $1
         GROUP BY a.business_id, a.ekleyen_id, a.created_at
         ORDER BY count(o.user_id) DESC, a.created_at, a.business_id
        """, karar_id, ben)]
    return {**k, "uyeler": uyeler, "adaylar": adaylar}


async def kararlarim(db: DB, user_id: UUID, limit: int = 30) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT k.*, (SELECT count(*) FROM karar_uyeler u WHERE u.karar_id = k.karar_id)::int AS uye_sayisi,
               (SELECT count(*) FROM karar_uyeler u WHERE u.karar_id = k.karar_id AND u.oy_verdi_at IS NOT NULL)::int AS oy_veren,
               (SELECT count(*) FROM karar_adaylar a WHERE a.karar_id = k.karar_id)::int AS aday_sayisi,
               (SELECT oy_verdi_at IS NOT NULL FROM karar_uyeler u WHERE u.karar_id = k.karar_id AND u.user_id = $1) AS oy_verdim
          FROM kararlar k JOIN karar_uyeler m ON m.karar_id = k.karar_id AND m.user_id = $1
         ORDER BY (k.durum = 'acik') DESC, k.created_at DESC
         LIMIT $2
        """, user_id, limit)
    return [dict(r) for r in rows]


async def uye_idleri(db: DB, karar_id: UUID) -> list[UUID]:
    return [r["user_id"] for r in await db.fetch("SELECT user_id FROM karar_uyeler WHERE karar_id = $1", karar_id)]


async def suresi_gecenler(db: DB, simdi: datetime | None = None) -> list[UUID]:
    simdi = simdi or datetime.now(timezone.utc)
    return [r["karar_id"] for r in await db.fetch(
        "SELECT karar_id FROM kararlar WHERE durum = 'acik' AND bitis_at <= $1", simdi)]


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
@dataclass
class YeniKarar:
    baslik: str
    sure_dk: int
    uye_idler: list[UUID]
    business_idler: list[UUID]
    zaman: datetime | None = None


async def olustur(pool: asyncpg.Pool, kuran: UUID, y: YeniKarar, simdi: datetime | None = None) -> UUID:
    simdi = simdi or datetime.now(timezone.utc)
    uyeler = list(dict.fromkeys([kuran, *y.uye_idler]))
    adaylar = list(dict.fromkeys(y.business_idler))
    if not UYE_MIN <= len(uyeler) <= UYE_MAX:
        raise KararHata(422, f"Karara sen dahil {UYE_MIN}–{UYE_MAX} kişi katılabilir.")
    if not ADAY_MIN <= len(adaylar) <= ADAY_MAX:
        raise KararHata(422, f"{ADAY_MIN}–{ADAY_MAX} aday ekle.")
    if not SURE_MIN <= y.sure_dk <= SURE_MAX:
        raise KararHata(422, "Oylama süresi 30 dakika ile 1 gün arasında olmalı.")
    if y.zaman is not None and y.zaman < simdi - timedelta(minutes=5):
        raise KararHata(422, "Geçmiş bir zaman seçilemez.")
    async with pool.acquire() as conn, conn.transaction():
        acik = await conn.fetchval("SELECT count(*) FROM kararlar WHERE kuran_id = $1 AND durum = 'acik'", kuran)
        if acik >= ACIK_SINIR:
            raise KararHata(409, f"Aynı anda en fazla {ACIK_SINIR} açık kararın olabilir.")
        karar_id = await conn.fetchval(
            "INSERT INTO kararlar (kuran_id, baslik, zaman, bitis_at) VALUES ($1, $2, $3, $4) RETURNING karar_id",
            kuran, y.baslik.strip(), y.zaman, simdi + timedelta(minutes=y.sure_dk))
        await conn.executemany("INSERT INTO karar_uyeler (karar_id, user_id) VALUES ($1, $2)",
                               [(karar_id, u) for u in uyeler])
        # clock_timestamp: aynı transaction'daki adaylar da sıralı zaman alsın ("önce eklenen" eşitlik kuralı)
        await conn.executemany("INSERT INTO karar_adaylar (karar_id, business_id, ekleyen_id, created_at) "
                               "VALUES ($1, $2, $3, clock_timestamp())",
                               [(karar_id, b, kuran) for b in adaylar])
        return karar_id


async def _acik_satir_kilitle(conn: asyncpg.Connection, karar_id: UUID, user_id: UUID) -> dict:
    k = await conn.fetchrow("SELECT * FROM kararlar WHERE karar_id = $1 FOR UPDATE", karar_id)
    if k is None or not await uye_mi(conn, karar_id, user_id):
        raise KararHata(404, "Karar bulunamadı.")
    if k["durum"] != "acik":
        raise KararHata(409, "Bu karar kapandı.")
    if k["bitis_at"] <= datetime.now(timezone.utc):
        raise KararHata(409, "Oylama süresi doldu.")
    return dict(k)


async def aday_ekle(pool: asyncpg.Pool, karar_id: UUID, user_id: UUID, business_id: UUID) -> None:
    async with pool.acquire() as conn, conn.transaction():
        await _acik_satir_kilitle(conn, karar_id, user_id)
        sayi = await conn.fetchval("SELECT count(*) FROM karar_adaylar WHERE karar_id = $1", karar_id)
        if sayi >= ADAY_MAX:
            raise KararHata(409, f"En fazla {ADAY_MAX} aday olabilir.")
        eklendi = await conn.fetchval(
            "INSERT INTO karar_adaylar (karar_id, business_id, ekleyen_id, created_at) VALUES ($1, $2, $3, clock_timestamp()) "
            "ON CONFLICT DO NOTHING RETURNING true", karar_id, business_id, user_id)
        if not eklendi:
            raise KararHata(409, "Bu işletme zaten aday.")


async def oyla(pool: asyncpg.Pool, karar_id: UUID, user_id: UUID, business_idler: list[UUID]) -> bool:
    """Kişinin onay kümesini değiştirir. Döner: herkes oy verdi mi (kapanış tetikleyicisi)."""
    async with pool.acquire() as conn, conn.transaction():
        await _acik_satir_kilitle(conn, karar_id, user_id)
        gecerli = {r["business_id"] for r in await conn.fetch(
            "SELECT business_id FROM karar_adaylar WHERE karar_id = $1", karar_id)}
        secim = set(business_idler)
        if not secim <= gecerli:
            raise KararHata(422, "Aday olmayan bir işletmeye oy verilemez.")
        await conn.execute("DELETE FROM karar_oylar WHERE karar_id = $1 AND user_id = $2", karar_id, user_id)
        if secim:
            await conn.executemany("INSERT INTO karar_oylar (karar_id, business_id, user_id) VALUES ($1, $2, $3)",
                                   [(karar_id, b, user_id) for b in secim])
        await conn.execute("UPDATE karar_uyeler SET oy_verdi_at = now() WHERE karar_id = $1 AND user_id = $2",
                           karar_id, user_id)
        eksik = await conn.fetchval(
            "SELECT count(*) FROM karar_uyeler WHERE karar_id = $1 AND oy_verdi_at IS NULL", karar_id)
        return eksik == 0


async def kapat(pool: asyncpg.Pool, karar_id: UUID, puanlar: dict) -> dict | None:
    """Açıksa kapatır ve kazananı yazar; zaten kapalıysa None (idempotent)."""
    async with pool.acquire() as conn, conn.transaction():
        k = await conn.fetchrow("SELECT durum FROM kararlar WHERE karar_id = $1 FOR UPDATE", karar_id)
        if k is None or k["durum"] != "acik":
            return None
        adaylar = [dict(r) for r in await conn.fetch(
            """
            SELECT a.business_id, a.created_at, count(o.user_id)::int AS onay
              FROM karar_adaylar a LEFT JOIN karar_oylar o USING (karar_id, business_id)
             WHERE a.karar_id = $1 GROUP BY a.business_id, a.created_at
            """, karar_id)]
        kazanan = kazanan_sec(adaylar, puanlar)
        await conn.execute(
            "UPDATE kararlar SET durum = 'kapandi', kazanan_business_id = $2, kapandi_at = now() WHERE karar_id = $1",
            karar_id, kazanan)
        return {"karar_id": karar_id, "kazanan": kazanan}


async def iptal(pool: asyncpg.Pool, karar_id: UUID, kuran: UUID) -> None:
    r = await pool.fetchval(
        "UPDATE kararlar SET durum = 'iptal', kapandi_at = now() WHERE karar_id = $1 AND kuran_id = $2 "
        "AND durum = 'acik' RETURNING true", karar_id, kuran)
    if not r:
        raise KararHata(404, "İptal edilecek açık karar bulunamadı.")


async def kullaniciyi_temizle(pool: asyncpg.Pool, user_id: UUID) -> int:
    """KVKK: kişinin oyları ve üyelikleri silinir; kurduğu açık kararlar iptal edilir."""
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("UPDATE kararlar SET durum = 'iptal', kapandi_at = now() "
                           "WHERE kuran_id = $1 AND durum = 'acik'", user_id)
        await conn.execute("DELETE FROM karar_oylar WHERE user_id = $1", user_id)
        n = await conn.execute("DELETE FROM karar_uyeler WHERE user_id = $1", user_id)
        return int(n.split()[-1])
