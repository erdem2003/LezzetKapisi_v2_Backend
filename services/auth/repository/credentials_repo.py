"""credentials tablosu — ham SQL sorguları (asyncpg)."""

from uuid import UUID

import asyncpg

# Pool da Connection da fetch/execute metodlarına sahip; ikisini de kabul ederiz.
DB = asyncpg.Pool | asyncpg.Connection


async def create_credential(db: DB, email: str, password_hash: str, role: str) -> UUID:
    """Yeni kimlik ekler, oluşturulan id'yi döner (email_verified varsayılan false)."""
    return await db.fetchval(
        """
        INSERT INTO credentials (email, password_hash, role)
        VALUES ($1, $2, $3)
        RETURNING id
        """,
        email, password_hash, role,
    )


async def get_credential_by_email(db: DB, email: str) -> asyncpg.Record | None:
    """E-posta ile kimlik getirir (login + 'email zaten var mı' kontrolü). Yoksa None."""
    return await db.fetchrow(
        """
        SELECT id, email, password_hash, role, email_verified, askiya_bitis, askiya_sebebi
        FROM credentials
        WHERE email = $1
        """,
        email,
    )


async def get_credential_by_id(db: DB, credential_id: UUID) -> asyncpg.Record | None:
    """id ile kimlik getirir. Yoksa None."""
    return await db.fetchrow(
        """
        SELECT id, email, role, email_verified, askiya_bitis, askiya_sebebi
        FROM credentials
        WHERE id = $1
        """,
        credential_id,
    )


async def set_email_verified(db: DB, credential_id: UUID) -> None:
    """E-posta doğrulandı olarak işaretler (verify başarılı olunca)."""
    await db.execute(
        """
        UPDATE credentials
        SET email_verified = true, verified_at = now()
        WHERE id = $1
        """,
        credential_id,
    )


async def claim_or_create_credential(db: DB, email: str, password_hash: str, role: str) -> UUID | None:
    """Kayıt için güvenli 'oluştur veya sahiplen' — e-posta squatting'ine karşı.

    - E-posta YOKSA               -> yeni kimlik oluşturur, id döner.
    - E-posta VAR + DOĞRULANMAMIŞ -> üstüne yazar (yeni şifre/rol), id döner (re-claim).
    - E-posta VAR + DOĞRULANMIŞ   -> hiçbir şey yapmaz, None döner (kayıt reddedilmeli).

    Prensip: doğrulanmamış hesap o e-postaya SAHİP değildir; kim doğrularsa sahiplenir.
    Tek atomik INSERT ... ON CONFLICT olduğu için yarış koşulundan bağımsız güvenlidir
    ve ayrı bir 'update_password' fonksiyonuna gerek bırakmaz.
    """
    return await db.fetchval(
        """
        INSERT INTO credentials (email, password_hash, role)
        VALUES ($1, $2, $3)
        ON CONFLICT (email) DO UPDATE
            SET password_hash = EXCLUDED.password_hash,
                role          = EXCLUDED.role
            WHERE credentials.email_verified = false
        RETURNING id
        """,
        email, password_hash, role,
    )


async def get_credential_with_password(db: DB, credential_id: UUID) -> asyncpg.Record | None:
    """id ile kimliği ŞİFRE HASH'İ DAHİL getirir — yalnızca #18 (hesap silme) kullanır.

    Ayrı fonksiyon çünkü password_hash'i varsayılan okuma yoluna koymak, onu yanlışlıkla
    bir yanıta sızdırma riskini her uca yayardı. Hash'e ihtiyacı olan tek yer burası."""
    return await db.fetchrow(
        """
        SELECT id, email, password_hash, role, email_verified
        FROM credentials
        WHERE id = $1
        """,
        credential_id,
    )


async def delete_credential(db: DB, credential_id: UUID) -> None:
    """#18 — kimliği siler. refresh_tokens ve email_verifications CASCADE ile gider
    (tüm oturumlar böylece yanar). İDEMPOTENT: kayıt yoksa da hata yok."""
    await db.execute("DELETE FROM credentials WHERE id = $1", credential_id)


async def list_ids_by_role(db: DB, hedef: str) -> list[UUID]:
    """#53 — admin bildirim yayını için hedef kitle. hedef: 'all' | 'user' | 'business'.

    'admin' rolündeki hesaplar HİÇBİR hedefe dahil edilmez (kendi kendine duyuru
    göndermenin bir anlamı yok, ayrıca gelecekte birden çok admin olursa bilinçli
    bir karar gerektirir — şimdilik sessizce dışarıda tutuluyor).
    """
    if hedef == "all":
        rows = await db.fetch(
            "SELECT id FROM credentials WHERE role IN ('user', 'business') AND email_verified = true",
        )
    else:
        rows = await db.fetch(
            "SELECT id FROM credentials WHERE role = $1 AND email_verified = true",
            hedef,
        )
    return [r["id"] for r in rows]
