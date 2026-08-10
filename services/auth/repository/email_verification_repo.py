"""email_verifications tablosu — doğrulama kodunun hash'i + deneme sayaçları.

credential_id UNIQUE olduğu için kişi başına tek satır bulunur.
Not: kodun kendisi değil, hash'i saklanır (bkz. security.hash_token).
"""

from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def create_verification(db: DB, credential_id: UUID, code_hash: str, expires_at: datetime) -> None:
    """Kayıt sırasında doğrulama satırı oluşturur.

    Kişinin zaten satırı varsa (tekrar kayıt denemesi) üstüne yazar ve sayaçları
    sıfırlar — UNIQUE(credential_id) sayesinde ON CONFLICT ile.
    """
    await db.execute(
        """
        INSERT INTO email_verifications (credential_id, code_hash, expires_at)
        VALUES ($1, $2, $3)
        ON CONFLICT (credential_id) DO UPDATE
        SET code_hash    = EXCLUDED.code_hash,
            expires_at   = EXCLUDED.expires_at,
            attempts     = 0,
            resend_count = 0,
            created_at   = now()
        """,
        credential_id, code_hash, expires_at,
    )


async def get_verification(db: DB, credential_id: UUID) -> asyncpg.Record | None:
    """Kişinin doğrulama satırını getirir (kod kontrolü için). Yoksa None."""
    return await db.fetchrow(
        """
        SELECT credential_id, code_hash, attempts, resend_count, expires_at
        FROM email_verifications
        WHERE credential_id = $1
        """,
        credential_id,
    )


async def get_verification_for_update(db: DB, credential_id: UUID) -> asyncpg.Record | None:
    """get_verification'ın kilitli sürümü — SADECE bir transaction içinde kullanılır.

    FOR UPDATE satırı kilitler: iki eşzamanlı doğrulama isteği aynı anda kod
    deneyip attempts sayacını bozamaz (biri diğerini bekler). Kaba kuvvet
    (brute-force) sayımı güvenilir kalır.
    """
    return await db.fetchrow(
        """
        SELECT credential_id, code_hash, attempts, resend_count, expires_at
        FROM email_verifications
        WHERE credential_id = $1
        FOR UPDATE
        """,
        credential_id,
    )


async def increment_attempts(db: DB, credential_id: UUID) -> int:
    """Yanlış kod girildi: attempts + 1 yapar, YENİ attempts değerini döner."""
    return await db.fetchval(
        """
        UPDATE email_verifications
        SET attempts = attempts + 1
        WHERE credential_id = $1
        RETURNING attempts
        """,
        credential_id,
    )


async def reset_with_new_code(db: DB, credential_id: UUID, code_hash: str, expires_at: datetime) -> int:
    """3 yanlıştan sonra (veya yeniden gönderimde): yeni kod, attempts=0,
    resend_count + 1. YENİ resend_count'u döner (cooldown/tavan kontrolü için)."""
    return await db.fetchval(
        """
        UPDATE email_verifications
        SET code_hash    = $2,
            expires_at   = $3,
            attempts     = 0,
            resend_count = resend_count + 1,
            created_at   = now()
        WHERE credential_id = $1
        RETURNING resend_count
        """,
        credential_id, code_hash, expires_at,
    )


async def delete_verification(db: DB, credential_id: UUID) -> None:
    """Doğrulama başarılı olunca satırı siler (artık gerekmez)."""
    await db.execute(
        "DELETE FROM email_verifications WHERE credential_id = $1",
        credential_id,
    )
