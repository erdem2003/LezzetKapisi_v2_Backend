"""
Faz 11 — masa rezervasyonu (hafiza/faz11.md).

- `acilis_araliklari` ve `slotlar` saf fonksiyonlardır (DB'siz birim testli): açılış saatleri +
  işletme ayarı + masalar + o günün dolu aralıklarından uygun saatleri ve önerilen masayı üretir.
- Çift rezervasyonu `rezervasyon_cakisma` EXCLUDE kısıtı engeller; buradaki kontrol yalnız
  kullanıcıya doğru mesaj/öneri vermek için. Kısıt ihlali `RezHata(409)`'a çevrilir.
- Durum geçişleri tek yerde (`GECISLER`); router yalnız çağırır.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from shared.mesafe import saat_bulunma_eki
import asyncpg

from services.business.repository import doluluk_repo as dr

DB = asyncpg.Pool | asyncpg.Connection
TR = ZoneInfo("Europe/Istanbul")

VARSAYILAN_AYAR = {"aktif": False, "otomatik_onay": False, "slot_dk": 30, "sure_dk": 90,
                   "min_onceden_dk": 60, "max_gun": 30, "iptal_son_dk": 120, "max_kisi": 8}
AKTIF = ("bekliyor", "onayli", "geldi")          # EXCLUDE kısıtının WHERE'i ile aynı
REZERVE_ONCE_DK = 30        # başlangıçtan bu kadar önce masa salonda "rezerve" görünür
REZERVE_SONRA_DK = 15       # ... ve başlangıçtan bu kadar sonrasına kadar (gecikme payı)
GELMEME_SINIR = 3           # 90 günde bu kadar gelmeme → engel
GELMEME_PENCERE_GUN = 90
ENGEL_GUN = 30              # son gelmemeden itibaren engel süresi
AKTIF_SINIR = 3             # bir kullanıcının bir işletmede aynı anda en fazla aktif rezervasyonu
HATIRLATMA_DK = 120         # başlangıçtan bu kadar önce hatırlatma push'u
GELDI_ERKEN_DK = 60         # "geldi" en erken başlangıçtan bu kadar önce işaretlenebilir


class RezHata(Exception):
    def __init__(self, kod: int, mesaj: str):
        super().__init__(mesaj)
        self.kod, self.mesaj = kod, mesaj


# ---------------------------------------------------------------------------
# Saf hesap
# ---------------------------------------------------------------------------
def _dk(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def acilis_araliklari(opening_hours: dict | None, gun: date) -> list[tuple[datetime, datetime]]:
    """O günün açık aralıkları (İstanbul saatiyle, aware). Anahtar "1"=Pazartesi … "7"=Pazar.
    Kapanış açılıştan küçük/eşitse gece yarısını geçer ("18:00"–"02:00"); "24:00" gün sonudur."""
    if not opening_hours:
        return []
    sonuc = []
    gece = datetime.combine(gun, time(0), TR)
    for acilis, kapanis in opening_hours.get(str(gun.isoweekday())) or []:
        a, k = _dk(acilis), _dk(kapanis)
        if k <= a:
            k += 24 * 60
        sonuc.append((gece + timedelta(minutes=a), gece + timedelta(minutes=k)))
    return sonuc


def _cakisir(araliklar, bas: datetime, bit: datetime) -> bool:
    return any(b < bit and bas < e for b, e in araliklar)


def masa_sirala(masalar: list[dict], kisi: int, manzara: bool = False) -> list[dict]:
    """Kişi sayısına yeten masalar; en az boş koltuk bırakan önce (büyük masa büyük gruba kalsın),
    manzara istenmişse manzaralılar önce, sonra kat sırası ve ad."""
    uyan = [m for m in masalar if m["koltuk"] >= kisi]
    return sorted(uyan, key=lambda m: ((not m["manzarali"]) if manzara else 0, m["koltuk"],
                                       m.get("alan_sira", 0), m["ad"]))


def slotlar(araliklar: list[tuple[datetime, datetime]], ayar: dict, masalar: list[dict],
            dolu: dict, kisi: int, simdi: datetime, manzara: bool = False) -> list[dict]:
    """Her slot: {baslangic, bitis, uygun, masa_sayisi, oneri}. `dolu`: masa_id → [(b, e)]."""
    if kisi > ayar["max_kisi"]:
        return []
    sure = timedelta(minutes=ayar["sure_dk"])
    adim = timedelta(minutes=ayar["slot_dk"])
    en_erken = simdi + timedelta(minutes=ayar["min_onceden_dk"])
    en_gec = simdi + timedelta(days=ayar["max_gun"])
    aday = masa_sirala(masalar, kisi, manzara)
    sonuc = []
    for acilis, kapanis in araliklar:
        t = acilis
        while t + sure <= kapanis:
            if en_erken <= t <= en_gec:
                bos = [m for m in aday if not _cakisir(dolu.get(m["masa_id"], ()), t, t + sure)]
                sonuc.append({"baslangic": t, "bitis": t + sure, "uygun": bool(bos),
                              "masa_sayisi": len(bos), "oneri": bos[0] if bos else None, "_bos": bos})
            t += adim
    return sonuc


# ---------------------------------------------------------------------------
# Okuma
# ---------------------------------------------------------------------------
async def ayar_getir(db: DB, bid: UUID) -> dict:
    r = await db.fetchrow(
        "SELECT aktif, otomatik_onay, slot_dk, sure_dk, min_onceden_dk, max_gun, iptal_son_dk, max_kisi "
        "FROM rezervasyon_ayar WHERE business_id = $1", bid)
    return dict(r) if r else dict(VARSAYILAN_AYAR)


async def aktif_olanlar(db: DB, ids: list[UUID]) -> set[str]:
    """Faz 12 — verilen işletmelerden rezervasyonu açık olanlar (liste filtresi, tek sorgu)."""
    if not ids:
        return set()
    rows = await db.fetch("SELECT business_id FROM rezervasyon_ayar WHERE aktif AND business_id = ANY($1::uuid[])", ids)
    return {str(r["business_id"]) for r in rows}


async def ayar_kaydet(db: DB, bid: UUID, degisen: dict) -> dict:
    yeni = {**await ayar_getir(db, bid), **degisen}
    kolonlar = list(VARSAYILAN_AYAR)
    await db.execute(
        f"INSERT INTO rezervasyon_ayar (business_id, {', '.join(kolonlar)}) "
        f"VALUES ($1, {', '.join(f'${i + 2}' for i in range(len(kolonlar)))}) "
        f"ON CONFLICT (business_id) DO UPDATE SET "
        f"{', '.join(f'{k} = EXCLUDED.{k}' for k in kolonlar)}, guncellendi_at = now()",
        bid, *[yeni[k] for k in kolonlar])
    return yeni


async def acilis_saatleri(db: DB, bid: UUID) -> dict | None:
    import json
    v = await db.fetchval("SELECT opening_hours FROM businesses WHERE business_id = $1", bid)
    return json.loads(v) if isinstance(v, str) else v


async def masa_listesi(db: DB, bid: UUID) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT m.masa_id, m.ad, m.koltuk, m.oturma, m.manzarali, a.ad AS alan_ad, a.sira AS alan_sira,
               a.manzara
          FROM salon_masalar m JOIN salon_alanlari a USING (alan_id)
         WHERE m.business_id = $1
        """, bid)
    return [dict(r) for r in rows]


async def dolu_araliklar(db: DB, bid: UUID, bas: datetime, bit: datetime) -> dict:
    rows = await db.fetch(
        "SELECT masa_id, lower(zaman) AS b, upper(zaman) AS e FROM rezervasyonlar "
        "WHERE business_id = $1 AND durum = ANY($2::text[]) AND masa_id IS NOT NULL "
        "AND zaman && tstzrange($3, $4)", bid, list(AKTIF), bas, bit)
    sonuc: dict = {}
    for r in rows:
        sonuc.setdefault(r["masa_id"], []).append((r["b"], r["e"]))
    return sonuc


async def gun_slotlari(db: DB, bid: UUID, gun: date, kisi: int, manzara: bool = False,
                       simdi: datetime | None = None, ayar: dict | None = None) -> list[dict]:
    simdi = simdi or datetime.now(timezone.utc)
    ayar = ayar or await ayar_getir(db, bid)
    araliklar = acilis_araliklari(await acilis_saatleri(db, bid), gun)
    if not araliklar:
        return []
    dolu = await dolu_araliklar(db, bid, araliklar[0][0], max(k for _, k in araliklar))
    return slotlar(araliklar, ayar, await masa_listesi(db, bid), dolu, kisi, simdi, manzara)


async def en_yakin_uygun(db: DB, bid: UUID, gun: date, kisi: int, manzara: bool = False,
                         gun_sayisi: int = 7) -> datetime | None:
    """Seçilen günde yer yoksa "en yakın uygun saat" önerisi (sonraki `gun_sayisi` gün)."""
    ayar = await ayar_getir(db, bid)
    for i in range(1, gun_sayisi + 1):
        for s in await gun_slotlari(db, bid, gun + timedelta(days=i), kisi, manzara, ayar=ayar):
            if s["uygun"]:
                return s["baslangic"]
    return None


_REZ_SECIM = """
    SELECT r.rez_id, r.business_id, b.business_name, b.latitude, b.longitude, r.masa_id, m.ad AS masa_ad, a.ad AS alan_ad,
           coalesce(m.manzarali, false) AS manzarali, coalesce(a.manzara, 'yok') AS manzara,
           r.user_id, r.ad, r.kisi, lower(r.zaman) AS baslangic, upper(r.zaman) AS bitis, r.durum,
           r.notu, r.created_at,
           lower(r.zaman) - make_interval(mins => coalesce(s.iptal_son_dk, 120)) AS iptal_son,
           (SELECT count(*) FROM rezervasyonlar g
             WHERE g.business_id = r.business_id AND g.user_id = r.user_id AND g.durum = 'gelmedi'
               AND lower(g.zaman) > now() - make_interval(days => {pencere}))::int AS gelmeme
      FROM rezervasyonlar r
      JOIN businesses b ON b.business_id = r.business_id
      LEFT JOIN salon_masalar m ON m.masa_id = r.masa_id
      LEFT JOIN salon_alanlari a ON a.alan_id = m.alan_id
      LEFT JOIN rezervasyon_ayar s ON s.business_id = r.business_id
""".format(pencere=GELMEME_PENCERE_GUN)


async def rez_getir(db: DB, rez_id: UUID) -> dict | None:
    r = await db.fetchrow(_REZ_SECIM + " WHERE r.rez_id = $1", rez_id)
    return dict(r) if r else None


async def isletme_listesi(db: DB, bid: UUID, gun: date) -> list[dict]:
    bas = datetime.combine(gun, time(0), TR)
    rows = await db.fetch(
        _REZ_SECIM + " WHERE r.business_id = $1 AND lower(r.zaman) >= $2 AND lower(r.zaman) < $3 "
        "ORDER BY lower(r.zaman), r.created_at", bid, bas, bas + timedelta(days=1))
    return [dict(r) for r in rows]


async def kullanici_listesi(db: DB, uid: UUID) -> list[dict]:
    rows = await db.fetch(_REZ_SECIM + " WHERE r.user_id = $1 ORDER BY lower(r.zaman) DESC LIMIT 100", uid)
    return [dict(r) for r in rows]


async def rezerve_masalar(db: DB, bid: UUID, simdi: datetime | None = None) -> dict:
    """Salonda "rezerve" görünecek masalar: onaylı rezervasyonu [başlangıç−30, başlangıç+15] dk
    içinde olanlar. Yazma yok — okumada hesaplanır (masa durumu çalışana ait kalır)."""
    simdi = simdi or datetime.now(timezone.utc)
    rows = await db.fetch(
        "SELECT masa_id, lower(zaman) AS b, ad, kisi FROM rezervasyonlar "
        "WHERE business_id = $1 AND durum = 'onayli' AND masa_id IS NOT NULL "
        "AND lower(zaman) BETWEEN $2 AND $3",
        bid, simdi - timedelta(minutes=REZERVE_SONRA_DK), simdi + timedelta(minutes=REZERVE_ONCE_DK))
    return {r["masa_id"]: {"baslangic": r["b"], "kisi": r["kisi"]} for r in rows}


async def masada_gelecek_var(db: DB, masa_id: UUID) -> bool:
    return await db.fetchval(
        "SELECT true FROM rezervasyonlar WHERE masa_id = $1 AND durum IN ('bekliyor', 'onayli') "
        "AND upper(zaman) > now() LIMIT 1", masa_id) is True


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------
@dataclass
class YeniRez:
    kisi: int
    baslangic: datetime
    ad: str
    masa_id: UUID | None = None
    notu: str | None = None
    manzara: bool = False


async def olustur(pool: asyncpg.Pool, bid: UUID, uid: UUID, y: YeniRez,
                  simdi: datetime | None = None) -> dict:
    simdi = simdi or datetime.now(timezone.utc)
    async with pool.acquire() as conn, conn.transaction():
        ayar = await ayar_getir(conn, bid)
        if not ayar["aktif"]:
            raise RezHata(409, "Bu işletme şu an rezervasyon almıyor.")
        if y.kisi > ayar["max_kisi"]:
            raise RezHata(409, f"Bu işletme en fazla {ayar['max_kisi']} kişilik rezervasyon alıyor.")
        g = await conn.fetchrow(
            "SELECT count(*) AS n, max(lower(zaman)) AS son FROM rezervasyonlar "
            "WHERE business_id = $1 AND user_id = $2 AND durum = 'gelmedi' "
            "AND lower(zaman) > $3", bid, uid, simdi - timedelta(days=GELMEME_PENCERE_GUN))
        if g["n"] >= GELMEME_SINIR and g["son"] > simdi - timedelta(days=ENGEL_GUN):
            bitis = (g["son"] + timedelta(days=ENGEL_GUN)).astimezone(TR)
            raise RezHata(403, f"Son 90 günde {g['n']} rezervasyona gelmedin; bu işletmede "
                               f"{bitis:%d.%m} tarihine kadar rezervasyon yapamazsın.")
        aktif = await conn.fetchval(
            "SELECT count(*) FROM rezervasyonlar WHERE business_id = $1 AND user_id = $2 "
            "AND durum IN ('bekliyor', 'onayli') AND upper(zaman) > $3", bid, uid, simdi)
        if aktif >= AKTIF_SINIR:
            raise RezHata(409, f"Bu işletmede en fazla {AKTIF_SINIR} aktif rezervasyonun olabilir.")

        bas = y.baslangic.astimezone(TR)
        slot = next((s for s in await gun_slotlari(conn, bid, bas.date(), y.kisi, y.manzara, simdi, ayar)
                     if s["baslangic"] == bas), None)
        if slot is None:
            raise RezHata(409, "Bu saat rezervasyona açık değil.")
        if y.masa_id is not None:
            masa = next((m for m in slot["_bos"] if m["masa_id"] == y.masa_id), None)
            if masa is None:
                raise RezHata(409, "Seçtiğin masa bu saatte uygun değil ya da kişi sayına küçük.")
        else:
            masa = slot["oneri"]
        if masa is None:
            raise RezHata(409, "Bu saatte uygun masa kalmadı; başka bir saat seç.")

        durum = "onayli" if ayar["otomatik_onay"] else "bekliyor"
        try:
            rez_id = await conn.fetchval(
                "INSERT INTO rezervasyonlar (business_id, masa_id, user_id, ad, kisi, zaman, durum, notu, "
                "karar_at) VALUES ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9, "
                "CASE WHEN $8 = 'onayli' THEN now() END) RETURNING rez_id",
                bid, masa["masa_id"], uid, y.ad.strip(), y.kisi, slot["baslangic"], slot["bitis"],
                durum, (y.notu or "").strip() or None)
        except asyncpg.ExclusionViolationError:
            raise RezHata(409, "Bu masa az önce doldu; başka bir saat ya da masa seç.")
        return await rez_getir(conn, rez_id)


# işlem → (izinli eski durumlar, yeni durum)
GECISLER = {
    "onayla": (("bekliyor",), "onayli"),
    "reddet": (("bekliyor", "onayli"), "reddedildi"),
    "geldi": (("bekliyor", "onayli"), "geldi"),
    "gelmedi": (("onayli",), "gelmedi"),
}


async def karar(pool: asyncpg.Pool, bid: UUID, rez_id: UUID, islem: str, yapan: UUID,
                simdi: datetime | None = None) -> dict:
    simdi = simdi or datetime.now(timezone.utc)
    eskiler, yeni = GECISLER[islem]
    async with pool.acquire() as conn, conn.transaction():
        r = await conn.fetchrow(
            "SELECT durum, masa_id, kisi, lower(zaman) AS b FROM rezervasyonlar "
            "WHERE rez_id = $1 AND business_id = $2 FOR UPDATE", rez_id, bid)
        if r is None:
            raise RezHata(404, "Rezervasyon bulunamadı.")
        if r["durum"] not in eskiler:
            raise RezHata(409, "Bu rezervasyon bu işlem için uygun durumda değil.")
        if islem == "onayla" and r["b"] <= simdi:
            raise RezHata(409, "Başlangıç saati geçmiş bir isteği onaylayamazsın.")
        if islem == "geldi" and simdi < r["b"] - timedelta(minutes=GELDI_ERKEN_DK):
            raise RezHata(409, "\"Geldi\" en erken başlangıçtan 1 saat önce işaretlenebilir.")
        if islem == "gelmedi" and simdi < r["b"]:
            raise RezHata(409, "\"Gelmedi\" ancak başlangıç saatinden sonra işaretlenebilir.")
        await conn.execute(
            "UPDATE rezervasyonlar SET durum = $2, karar_veren_id = $3, karar_at = now() WHERE rez_id = $1",
            rez_id, yeni, yapan)
        if islem == "geldi" and r["masa_id"] is not None:
            # Doluluk ile tek kaynak: masa dolu olur, olay ve kalma süresi mevcut akıştan işler.
            await dr.masa_durum(conn, bid, r["masa_id"], yapan, "dolu", r["kisi"])
        return await rez_getir(conn, rez_id)


async def masa_degistir(pool: asyncpg.Pool, bid: UUID, rez_id: UUID, masa_id: UUID) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        r = await conn.fetchrow(
            "SELECT durum, kisi FROM rezervasyonlar WHERE rez_id = $1 AND business_id = $2 FOR UPDATE",
            rez_id, bid)
        if r is None:
            raise RezHata(404, "Rezervasyon bulunamadı.")
        if r["durum"] not in ("bekliyor", "onayli"):
            raise RezHata(409, "Yalnız bekleyen ya da onaylı rezervasyonun masası değişir.")
        koltuk = await conn.fetchval(
            "SELECT koltuk FROM salon_masalar WHERE masa_id = $1 AND business_id = $2", masa_id, bid)
        if koltuk is None:
            raise RezHata(404, "Masa bulunamadı.")
        if koltuk < r["kisi"]:
            raise RezHata(409, f"Bu masa {koltuk} kişilik; rezervasyon {r['kisi']} kişi.")
        try:
            await conn.execute("UPDATE rezervasyonlar SET masa_id = $2 WHERE rez_id = $1", rez_id, masa_id)
        except asyncpg.ExclusionViolationError:
            raise RezHata(409, "Bu masa o saatte başka bir rezervasyonda.")
        return await rez_getir(conn, rez_id)


async def kullanici_iptal(pool: asyncpg.Pool, uid: UUID, rez_id: UUID,
                          simdi: datetime | None = None) -> dict:
    simdi = simdi or datetime.now(timezone.utc)
    async with pool.acquire() as conn, conn.transaction():
        r = await rez_getir(conn, rez_id)
        if r is None or r["user_id"] != uid:
            raise RezHata(404, "Rezervasyon bulunamadı.")
        if r["durum"] not in ("bekliyor", "onayli"):
            raise RezHata(409, "Bu rezervasyon zaten kapanmış.")
        if r["durum"] == "onayli" and simdi > r["iptal_son"]:
            saat = f"{r['iptal_son'].astimezone(TR):%H:%M}"
            raise RezHata(409, f"Ücretsiz iptal süresi {saat}'{saat_bulunma_eki(saat)} doldu.")
        await conn.execute("UPDATE rezervasyonlar SET durum = 'iptal', karar_at = now() WHERE rez_id = $1",
                           rez_id)
        r["durum"] = "iptal"
        return r


async def zamanlayici(pool: asyncpg.Pool, tur: str, rez_id: UUID,
                      simdi: datetime | None = None) -> dict | None:
    """Worker'ın iç ucu. 'hatirlatma': onaylı ve henüz başlamamışsa satırı döndürür (push).
    'sure': başlangıca kadar onaylanmamış istek → 'suresi_doldu'. Uygulanamıyorsa None (no-op)."""
    simdi = simdi or datetime.now(timezone.utc)
    async with pool.acquire() as conn, conn.transaction():
        r = await rez_getir(conn, rez_id)
        if r is None:
            return None
        if tur == "hatirlatma":
            return r if r["durum"] == "onayli" and r["baslangic"] > simdi else None
        if tur == "sure" and r["durum"] == "bekliyor" and r["baslangic"] <= simdi:
            await conn.execute("UPDATE rezervasyonlar SET durum = 'suresi_doldu', karar_at = now() "
                               "WHERE rez_id = $1", rez_id)
            r["durum"] = "suresi_doldu"
            return r
        return None
