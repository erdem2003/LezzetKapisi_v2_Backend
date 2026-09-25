"""
Admin paneli (Faz 9) — auth_db sorguları: denetim kaydı, hesap askıya alma, kayıt IP özeti,
uyarı kararları. Ham SQL (asyncpg), proje deseni.
"""

import json
from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


# ---------------------------------------------------------------------------
# Denetim kaydı
# ---------------------------------------------------------------------------
async def denetim_ekle(db: DB, kayit_id: UUID, admin_id: UUID, islem: str, hedef_tur: str,
                       hedef_id: str, ayrinti: dict) -> bool:
    """İdempotent: aynı kayit_id ikinci kez gelirse (worker at-least-once) yazılmaz."""
    return await db.fetchval(
        """
        INSERT INTO admin_denetim (kayit_id, admin_id, islem, hedef_tur, hedef_id, ayrinti)
        VALUES ($1, $2, $3, $4, $5, $6::jsonb)
        ON CONFLICT (kayit_id) DO NOTHING
        RETURNING true
        """,
        kayit_id, admin_id, islem, hedef_tur, hedef_id, json.dumps(ayrinti, ensure_ascii=False),
    ) is True


async def denetim_listele(db: DB, limit: int, hedef_id: str | None = None) -> list[asyncpg.Record]:
    """En yeni kararlar önce. `hedef_id` verilirse o hesabın/içeriğin geçmişi — hesap için
    içerik kararları da gelir (ayrinti.kullanici_id = içeriğin yazarı)."""
    return await db.fetch(
        """
        SELECT d.kayit_id, d.admin_id, c.email AS admin_email, d.islem, d.hedef_tur,
               d.hedef_id, d.ayrinti, d.created_at
          FROM admin_denetim d
          LEFT JOIN credentials c ON c.id = d.admin_id
         WHERE ($2::text IS NULL OR d.hedef_id = $2 OR d.ayrinti->>'kullanici_id' = $2)
         ORDER BY d.created_at DESC
         LIMIT $1
        """,
        limit, hedef_id,
    )


# ---------------------------------------------------------------------------
# Askıya alma
# ---------------------------------------------------------------------------
async def askiya_al(db: DB, kimlik: UUID, bitis: datetime | None, sebep: str) -> asyncpg.Record | None:
    """bitis None → kalıcı (9999-12-31). Admin hesabı askıya alınamaz (WHERE role <> 'admin')."""
    return await db.fetchrow(
        """
        UPDATE credentials
           SET askiya_bitis = COALESCE($2, '9999-12-31'::timestamptz), askiya_sebebi = $3
         WHERE id = $1 AND role <> 'admin'
        RETURNING id, email, role, askiya_bitis
        """,
        kimlik, bitis, sebep,
    )


async def askiyi_kaldir(db: DB, kimlik: UUID) -> bool:
    return await db.fetchval(
        "UPDATE credentials SET askiya_bitis = NULL, askiya_sebebi = NULL "
        "WHERE id = $1 AND askiya_bitis IS NOT NULL RETURNING true",
        kimlik,
    ) is True


# ---------------------------------------------------------------------------
# Kayıt IP özeti (KVKK: düz IP yok, 30 gün sonra silinir)
# ---------------------------------------------------------------------------
async def kayit_ip_yaz(db: DB, kimlik: UUID, ip_hash: str) -> None:
    await db.execute(
        "UPDATE credentials SET kayit_ip_hash = $2, kayit_ip_at = now() WHERE id = $1",
        kimlik, ip_hash,
    )


async def eski_ip_ozetlerini_sil(db: DB) -> None:
    """Tembel saklama sınırı: kayıt yolunda çağrılır (cronjob yok)."""
    await db.execute(
        "UPDATE credentials SET kayit_ip_hash = NULL, kayit_ip_at = NULL "
        "WHERE kayit_ip_at < now() - interval '30 days'"
    )


# ---------------------------------------------------------------------------
# Uyarı kararları
# ---------------------------------------------------------------------------
async def uyari_karar_ver(db: DB, anahtar: str, karar: str, admin_id: UUID) -> None:
    await db.execute(
        """
        INSERT INTO admin_uyari_karar (anahtar, karar, admin_id) VALUES ($1, $2, $3)
        ON CONFLICT (anahtar) DO UPDATE SET karar = EXCLUDED.karar,
            admin_id = EXCLUDED.admin_id, created_at = now()
        """,
        anahtar, karar, admin_id,
    )


async def kararli_uyarilar(db: DB) -> set[str]:
    return {r["anahtar"] for r in await db.fetch("SELECT anahtar FROM admin_uyari_karar")}


# ---------------------------------------------------------------------------
# Kullanıcı yönetimi (arama + detay)
# ---------------------------------------------------------------------------
_KIMLIK_ALANLARI = "id, email, role, email_verified, created_at, askiya_bitis, askiya_sebebi"


async def email_ile_ara(db: DB, q: str, limit: int = 20) -> list[asyncpg.Record]:
    """E-posta öneki (email UNIQUE indeksi `text_pattern_ops` değil; küçük tablo, LIMIT'li)."""
    desen = q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return await db.fetch(
        f"SELECT {_KIMLIK_ALANLARI} FROM credentials "
        "WHERE lower(email) LIKE $1 ESCAPE '\\' ORDER BY email LIMIT $2",
        desen, limit,
    )


async def kimlikleri_getir(db: DB, kimlikler: list[UUID]) -> list[asyncpg.Record]:
    if not kimlikler:
        return []
    return await db.fetch(
        f"SELECT {_KIMLIK_ALANLARI} FROM credentials WHERE id = ANY($1::uuid[])", kimlikler,
    )


async def kimlik_getir(db: DB, kimlik: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(f"SELECT {_KIMLIK_ALANLARI} FROM credentials WHERE id = $1", kimlik)


# ---------------------------------------------------------------------------
# F4 — IP sinyalleri (yalnız HMAC özeti; 30 gün sonra silinir)
# ---------------------------------------------------------------------------
async def ayni_ip_kayitlar(db: DB, esik: int) -> list[asyncpg.Record]:
    """Son 24 saatte aynı IP özetinden `esik`+ kayıt (admin hesapları hariç)."""
    return await db.fetch(
        """
        SELECT kayit_ip_hash, array_agg(id ORDER BY created_at) AS kimlikler,
               array_agg(email ORDER BY created_at) AS epostalar
          FROM credentials
         WHERE kayit_ip_hash IS NOT NULL AND created_at > now() - interval '24 hours'
           AND role <> 'admin'
         GROUP BY kayit_ip_hash
        HAVING count(*) >= $1
        """,
        esik,
    )


async def ip_ozetleri(db: DB, kimlikler: list[UUID]) -> dict[str, str]:
    """kimlik → IP özeti (özeti olmayan/silinmiş olanlar dönmez)."""
    if not kimlikler:
        return {}
    rows = await db.fetch(
        "SELECT id, kayit_ip_hash FROM credentials "
        "WHERE id = ANY($1::uuid[]) AND kayit_ip_hash IS NOT NULL",
        kimlikler,
    )
    return {str(r["id"]): r["kayit_ip_hash"] for r in rows}


async def son_hesaplar(db: DB, filtre: str, limit: int = 30) -> list[asyncpg.Record]:
    """Arama yokken liste: en yeni hesaplar (askıda/işletme filtresi SQL'de)."""
    kosul = {
        "askida": "askiya_bitis > now()",
        "isletme": "role = 'business'",
    }.get(filtre, "true")
    return await db.fetch(
        f"SELECT {_KIMLIK_ALANLARI} FROM credentials WHERE role <> 'admin' AND {kosul} "
        "ORDER BY created_at DESC LIMIT $1",
        limit,
    )


async def hesap_sayilari(db: DB) -> asyncpg.Record:
    return await db.fetchrow(
        "SELECT count(*) AS toplam, count(*) FILTER (WHERE askiya_bitis > now()) AS askida "
        "FROM credentials WHERE role <> 'admin'"
    )
