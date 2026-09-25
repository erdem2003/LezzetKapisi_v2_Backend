"""refresh_tokens tablosu — refresh token'ların HASH'i tutulur (token_hash).

Düz token asla saklanmaz; gelen token doğrularken hash'lenip karşılaştırılır
(bkz. security.hash_token).

C4 — `revoked` SÜTUNUNUN ANLAMI DARALDI:
    revoked = true  ⇔  "bu token rotasyonla HARCANDI (yerine yenisi basıldı)"

    Sadece rotasyon bu bayrağı kaldırır. Çıkış (logout / logout-all) satırı
    SİLER, işaretlemez. Ayrım şart, yoksa çıkış yapmış bir kullanıcının eski
    token'ı tekrar gelince "çalıntı" sanılır ve o kişinin tüm oturumları
    boşuna kapatılırdı. Silinen satır aranınca hiç bulunmaz → sade 401.

    Böylece "harcanmış token yeniden geldi" sinyali YALNIZCA gerçek şüpheli
    durumu gösterir: aynı token'ın iki sahibi var.
"""

from datetime import datetime
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def create_refresh_token(db: DB, subject_id: UUID, token_hash: str, expires_at: datetime) -> UUID:
    """Login'de ve her rotasyonda üretilen refresh token'ın kaydını açar, id'sini döner."""
    return await db.fetchval(
        """
        INSERT INTO refresh_tokens (subject_id, token_hash, expires_at)
        VALUES ($1, $2, $3)
        RETURNING id
        """,
        subject_id, token_hash, expires_at,
    )


async def get_by_hash(db: DB, token_hash: str) -> asyncpg.Record | None:
    """Token'ı DURUMUNA BAKMADAN bulur (/auth/refresh).

    `revoked` alanını da döndürür: çağıran taraf "geçerli" ile "harcanmış"ı
    ayırt edebilsin diye. Harcanmış bir token'ın yeniden gelmesi çalıntı sinyalidir.
    """
    return await db.fetchrow(
        """
        SELECT id, subject_id, expires_at, revoked
        FROM refresh_tokens
        WHERE token_hash = $1
        """,
        token_hash,
    )


async def mark_rotated(db: DB, token_hash: str) -> bool:
    """Token'ı 'harcandı' olarak işaretler (yalnızca rotasyon kullanır).

    Satır SİLİNMEZ: yeniden kullanım tespiti bu satırın varlığına dayanıyor.
    Silseydik çalınan token ikinci kez geldiğinde "bilinmeyen token" görünür,
    hırsızlık sinyali kaybolurdu.
    """
    # KOŞULLU (2026-09-25): iki istek aynı token'la aynı anda gelirse ikisi de okumada
    # revoked=false görüyordu ve İKİ geçerli zincir doğuyordu (çalıntı tespiti atlanıyordu).
    # Şimdi yalnız BİRİ satırı çevirir; diğerine False döner ve yeniden kullanım sayılır.
    return await db.fetchval(
        "UPDATE refresh_tokens SET revoked = true WHERE token_hash = $1 AND revoked = false "
        "RETURNING true",
        token_hash,
    ) is True


async def delete_refresh_token(db: DB, token_hash: str) -> None:
    """Tek bir oturumu kapatır (logout). Token bilinmiyorsa sessizce hiçbir şey olmaz."""
    await db.execute("DELETE FROM refresh_tokens WHERE token_hash = $1", token_hash)


async def delete_all_for_subject(db: DB, subject_id: UUID) -> None:
    """Kullanıcının TÜM oturumlarını kapatır.

    İki yerde kullanılır: `/auth/logout-all` (kullanıcı istedi) ve yeniden kullanım
    tespiti (sistem karar verdi). İkisinde de sonuç aynı: o kullanıcıya ait hiçbir
    refresh token kalmaz, herkes yeniden giriş yapmak zorundadır.
    """
    await db.execute("DELETE FROM refresh_tokens WHERE subject_id = $1", subject_id)
