"""refresh_tokens tablosu — refresh token'ların HASH'i tutulur (token_hash).

Düz token asla saklanmaz; gelen token doğrularken hash'lenip karşılaştırılır
(bkz. security.hash_token).
"""

from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def create_refresh_token(db: DB, subject_id: UUID, token_hash: str, expires_at: datetime) -> UUID:
    """Login'de üretilen refresh token'ın kaydını açar, id'sini döner."""
    return await db.fetchval(
        """
        INSERT INTO refresh_tokens (subject_id, token_hash, expires_at)
        VALUES ($1, $2, $3)
        RETURNING id
        """,
        subject_id, token_hash, expires_at,
    )


async def get_active_by_hash(db: DB, token_hash: str) -> asyncpg.Record | None:
    """Geçerli (iptal edilmemiş, süresi dolmamış) token'ı hash'iyle bulur (/auth/refresh)."""
    return await db.fetchrow(
        """
        SELECT id, subject_id, expires_at
        FROM refresh_tokens
        WHERE token_hash = $1 AND revoked = false AND expires_at > now()
        """,
        token_hash,
    )


async def revoke_refresh_token(db: DB, token_hash: str) -> None:
    """Tek bir token'ı iptal eder (logout / rotasyon)."""
    await db.execute(
        "UPDATE refresh_tokens SET revoked = true WHERE token_hash = $1",
        token_hash,
    )


async def revoke_all_for_subject(db: DB, subject_id: UUID) -> None:
    """Kullanıcının TÜM token'larını iptal eder (tüm cihazlardan çıkış / şifre değişimi)."""
    await db.execute(
        "UPDATE refresh_tokens SET revoked = true WHERE subject_id = $1",
        subject_id,
    )
