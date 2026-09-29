"""
Sohbet deposu — ham SQL (asyncpg).

İki sohbet türü tek tabloda: 'dm' (iki kullanıcı) ve 'business' (kullanıcı ↔ işletme).
Tür ayrımı CHECK + kısmi UNIQUE indekslerle korunur (bkz. migration).

Sayfalama İMLEÇLİDİR (`before` = zaman damgası), OFFSET yok: sohbet akarken OFFSET
kayar ve aynı mesaj iki kez görünür ya da atlanır.
"""

from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

_CONV_COLS = "conversation_id, kind, user_low, user_high, business_id, created_at, last_message_at"
_MSG_COLS = ("message_id, conversation_id, sender_id, sender_role, kind, ref_id, body, "
             "created_at, sender_anonymized")


def _sirali(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


# ---------------------------------------------------------------------------
# Sohbet
# ---------------------------------------------------------------------------
async def dm_getir_veya_ac(pool: asyncpg.Pool, a: UUID, b: UUID) -> asyncpg.Record:
    """İki kullanıcı arasındaki sohbet — yoksa açar (idempotent).

    ON CONFLICT: iki kişi aynı anda "sohbet aç" derse ikinci istek hata almaz,
    var olanı alır."""
    low, high = _sirali(a, b)
    row = await pool.fetchrow(
        f"""
        INSERT INTO conversations (kind, user_low, user_high) VALUES ('dm', $1, $2)
        ON CONFLICT DO NOTHING
        RETURNING {_CONV_COLS}
        """,
        low, high,
    )
    if row is not None:
        return row
    return await pool.fetchrow(
        f"SELECT {_CONV_COLS} FROM conversations WHERE kind = 'dm' AND user_low = $1 AND user_high = $2",
        low, high,
    )


async def isletme_sohbeti_getir_veya_ac(
    pool: asyncpg.Pool, user_id: UUID, business_id: UUID
) -> asyncpg.Record:
    """Kullanıcı ↔ işletme sohbeti — YALNIZCA kullanıcı açabilir (router zorlar)."""
    row = await pool.fetchrow(
        f"""
        INSERT INTO conversations (kind, user_low, business_id) VALUES ('business', $1, $2)
        ON CONFLICT DO NOTHING
        RETURNING {_CONV_COLS}
        """,
        user_id, business_id,
    )
    if row is not None:
        return row
    return await pool.fetchrow(
        f"SELECT {_CONV_COLS} FROM conversations "
        "WHERE kind = 'business' AND user_low = $1 AND business_id = $2",
        user_id, business_id,
    )


async def sohbet_getir(db: DB, conversation_id: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(
        f"SELECT {_CONV_COLS} FROM conversations WHERE conversation_id = $1", conversation_id
    )


def katilimci_mi(conv: asyncpg.Record, kimlik: UUID, rol: str) -> bool:
    """Bu hesap bu sohbetin tarafı mı?

    İşletme sohbetinde işletme tarafı `business_id` ile eşleşir; kullanıcı tarafı
    `user_low`. Rol kontrolü de yapılır: aynı UUID hem kullanıcı hem işletme hesabı
    olamaz ama yetki kararını role bakmadan vermek ileride sessiz bir hataya açık."""
    if conv["kind"] == "dm":
        return rol == "user" and kimlik in (conv["user_low"], conv["user_high"])
    if rol == "user":
        return kimlik == conv["user_low"]
    return kimlik == conv["business_id"]


async def sohbetlerim(db: DB, kimlik: UUID, rol: str, limit: int = 50) -> list[asyncpg.Record]:
    """Sohbet listesi: son mesaj + okunmamış sayısı ile TEK sorguda.

    Okunmamış sayısı LATERAL alt sorguyla hesaplanır — liste ekranı için N+1
    istek yerine tek gidiş. Kendi mesajların sayılmaz (`sender_id <> $1`)."""
    kosul = (
        "(c.user_low = $1 OR c.user_high = $1)" if rol == "user" else "c.business_id = $1"
    )
    return await db.fetch(
        f"""
        SELECT {', '.join('c.' + k.strip() for k in _CONV_COLS.split(','))},
               son.body        AS last_body,
               son.kind        AS last_kind,
               son.sender_id   AS last_sender_id,
               son.created_at  AS last_created_at,
               COALESCE(okunmamis.adet, 0) AS unread,
               -- Karşı tarafın okuma imleci: mobil çift tiki sohbet açılırken de doğru
               -- çizsin (yalnız canlı 'message.read' olayına bağlı kalmasın).
               (SELECT max(r.last_read_at) FROM conversation_reads r
                 WHERE r.conversation_id = c.conversation_id AND r.reader_id <> $1
               ) AS other_last_read_at
        FROM conversations c
        LEFT JOIN LATERAL (
            SELECT m.body, m.kind, m.sender_id, m.created_at
            FROM messages m
            WHERE m.conversation_id = c.conversation_id
            ORDER BY m.created_at DESC
            LIMIT 1
        ) son ON true
        LEFT JOIN LATERAL (
            SELECT count(*) AS adet
            FROM messages m
            WHERE m.conversation_id = c.conversation_id
              AND m.sender_id <> $1
              AND m.created_at > COALESCE(
                  (SELECT r.last_read_at FROM conversation_reads r
                    WHERE r.conversation_id = c.conversation_id AND r.reader_id = $1),
                  'epoch'::timestamptz)
        ) okunmamis ON true
        WHERE {kosul}
        ORDER BY c.last_message_at DESC
        LIMIT $2
        """,
        kimlik, limit,
    )


# ---------------------------------------------------------------------------
# Mesaj
# ---------------------------------------------------------------------------
async def mesaj_yaz(
    pool: asyncpg.Pool,
    conversation_id: UUID,
    sender_id: UUID,
    sender_role: str,
    body: str,
    kind: str = "text",
    ref_id: UUID | None = None,
) -> asyncpg.Record:
    """Mesajı yaz ve sohbetin son-mesaj zamanını tazele — TEK transaction.

    Sıra önemli: ÖNCE veritabanı, SONRA (router'da) Pub/Sub duyurusu. Tersi olsaydı
    duyuru gidip yazma patlayınca alıcı olmayan bir mesajı görürdü."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                f"""
                INSERT INTO messages (conversation_id, sender_id, sender_role, kind, ref_id, body)
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING {_MSG_COLS}
                """,
                conversation_id, sender_id, sender_role, kind, ref_id, body,
            )
            await conn.execute(
                "UPDATE conversations SET last_message_at = $2 WHERE conversation_id = $1",
                conversation_id, row["created_at"],
            )
            return row


async def mesajlar(
    db: DB,
    conversation_id: UUID,
    before: datetime | None = None,
    after: datetime | None = None,
    limit: int = 50,
) -> list[asyncpg.Record]:
    """İmleçli sayfalama.

    `before` → geçmişe doğru (sohbeti yukarı kaydırma), en yeni önce.
    `after`  → çevrimdışıyken kaçırdıklarım (yeniden bağlanma), en eski önce.
    İkisi birden verilmez; router sadece birini geçirir."""
    if after is not None:
        return await db.fetch(
            f"SELECT {_MSG_COLS} FROM messages "
            "WHERE conversation_id = $1 AND created_at > $2 ORDER BY created_at ASC LIMIT $3",
            conversation_id, after, limit,
        )
    if before is not None:
        return await db.fetch(
            f"SELECT {_MSG_COLS} FROM messages "
            "WHERE conversation_id = $1 AND created_at < $2 ORDER BY created_at DESC LIMIT $3",
            conversation_id, before, limit,
        )
    return await db.fetch(
        f"SELECT {_MSG_COLS} FROM messages "
        "WHERE conversation_id = $1 ORDER BY created_at DESC LIMIT $2",
        conversation_id, limit,
    )


async def mesaj_getir(db: DB, message_id: UUID) -> asyncpg.Record | None:
    return await db.fetchrow(
        f"SELECT {_MSG_COLS} FROM messages WHERE message_id = $1", message_id
    )


async def okundu_isaretle(db: DB, conversation_id: UUID, reader_id: UUID) -> datetime:
    """Okundu imlecini şimdiye çek (upsert). Dönen zaman karşı tarafa duyurulur."""
    return await db.fetchval(
        """
        INSERT INTO conversation_reads (conversation_id, reader_id, last_read_at)
        VALUES ($1, $2, now())
        ON CONFLICT (conversation_id, reader_id)
        DO UPDATE SET last_read_at = EXCLUDED.last_read_at
        RETURNING last_read_at
        """,
        conversation_id, reader_id,
    )


def karsi_taraf(conv: asyncpg.Record, kimlik: UUID) -> UUID:
    """Sohbetteki ÖTEKİ tarafın kimliği (bildirim ve Pub/Sub hedefi)."""
    if conv["kind"] == "dm":
        return conv["user_high"] if kimlik == conv["user_low"] else conv["user_low"]
    return conv["business_id"] if kimlik == conv["user_low"] else conv["user_low"]


async def isletme_sohbetleri(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    """İşletmenin tüm sohbetleri (kullanıcı + sohbet id) — mesajlaşma aç/kapa olayını
    açık sohbet ekranlarına canlı yaymak için."""
    return await db.fetch(
        "SELECT conversation_id, user_low FROM conversations "
        "WHERE kind = 'business' AND business_id = $1",
        business_id,
    )


# ---------------------------------------------------------------------------
# Engelleme (yalnız işletme tarafı) ve şikâyet
# ---------------------------------------------------------------------------
async def engelli_mi(db: DB, business_id: UUID, user_id: UUID) -> bool:
    return await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM business_blocks WHERE business_id = $1 AND user_id = $2)",
        business_id, user_id,
    )


async def engelle(db: DB, business_id: UUID, user_id: UUID, reason: str | None) -> None:
    await db.execute(
        "INSERT INTO business_blocks (business_id, user_id, reason) VALUES ($1, $2, $3) "
        "ON CONFLICT (business_id, user_id) DO UPDATE SET reason = EXCLUDED.reason",
        business_id, user_id, reason,
    )


async def engeli_kaldir(db: DB, business_id: UUID, user_id: UUID) -> bool:
    row = await db.fetchrow(
        "DELETE FROM business_blocks WHERE business_id = $1 AND user_id = $2 RETURNING business_id",
        business_id, user_id,
    )
    return row is not None


async def engellenenler(db: DB, business_id: UUID) -> list[asyncpg.Record]:
    return await db.fetch(
        "SELECT user_id, reason, created_at FROM business_blocks "
        "WHERE business_id = $1 ORDER BY created_at DESC",
        business_id,
    )


async def sikayet_et(db: DB, message_id: UUID, reporter_id: UUID, reason: str) -> bool:
    """Mesajı bildir. Aynı kişi aynı mesajı ikinci kez bildirirse False (kuyruk şişmesin)."""
    try:
        await db.execute(
            "INSERT INTO message_reports (message_id, reporter_id, reason) VALUES ($1, $2, $3)",
            message_id, reporter_id, reason,
        )
        return True
    except asyncpg.exceptions.UniqueViolationError:
        return False


async def sikayetler(db: DB, status: str, limit: int, offset: int) -> list[asyncpg.Record]:
    """Admin moderasyon kuyruğu — business_comment_reports listesiyle aynı biçim."""
    return await db.fetch(
        """
        SELECT r.report_id, r.message_id, r.reporter_id, r.reason, r.status, r.created_at,
               m.body, m.sender_id, m.conversation_id
        FROM message_reports r
        JOIN messages m ON m.message_id = r.message_id
        WHERE r.status = $1
        ORDER BY r.created_at
        LIMIT $2 OFFSET $3
        """,
        status, limit, offset,
    )


async def sikayeti_karara_bagla(pool: asyncpg.Pool, report_id: UUID, status: str) -> bool:
    """'reviewed' = dursun, 'removed' = mesaj metnini kaldır.

    Mesaj SATIRI silinmez: sohbetin akışı bozulmasın ve karar denetlenebilsin diye
    metin yerine sabit bir ifade yazılır (yorum moderasyonundaki 'gizle' kararının
    mesaja uyarlanmış hâli)."""
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "UPDATE message_reports SET status = $2 WHERE report_id = $1 AND status = 'pending' "
                "RETURNING message_id",
                report_id, status,
            )
            if row is None:
                return False
            if status == "removed":
                await conn.execute(
                    "UPDATE messages SET body = 'Bu mesaj moderasyon kararıyla kaldırıldı.', "
                    "kind = 'text', ref_id = NULL WHERE message_id = $1",
                    row["message_id"],
                )
            return True


# ---------------------------------------------------------------------------
# KVKK
# ---------------------------------------------------------------------------
async def kullaniciyi_anonimlestir(db: DB, user_id: UUID) -> int:
    """Hesap silindi: mesaj METNİ kalır, gönderen kimliği gösterilmez (ürün kararı).

    Karşı tarafın sohbet geçmişi delik deşik olmasın diye satır silinmiyor;
    `sender_anonymized` true olunca istemci 'Şu an kullanılmıyor' gösterir."""
    sonuc = await db.execute(
        "UPDATE messages SET sender_anonymized = true "
        "WHERE sender_id = $1 AND sender_anonymized = false",
        user_id,
    )
    return int(sonuc.split()[-1])
