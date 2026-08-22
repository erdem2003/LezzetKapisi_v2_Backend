"""
Cihaz jetonları (#13) — push bildirimi göndermek için gereken FCM adresleri.

NEDEN auth_db: jeton bir KULLANICIYA değil bir HESABA aittir ve `credentials` her iki
rolü de (user + business) tutan tek tablodur. Desen `refresh_tokens`'ın aynısı.

Push Worker bu tabloyu DOĞRUDAN OKUMAZ — auth'un internal ucundan sorar
(worker başka servisin DB'sine dokunmaz kuralı).
"""

from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection


async def upsert_token(db: DB, token: str, subject_id: UUID, platform: str = "android") -> None:
    """Cihaz jetonunu kaydeder/tazeler.

    ⚠️ ÇAKIŞMADA SAHİP DEĞİŞİR (subject_id de güncellenir), yeni satır AÇILMAZ.
    Sebep: aynı jeton başka bir hesaba geçebilir — telefonunu devreden kullanıcı ya da
    aynı cihazda ikinci hesapla giriş. Sahip güncellenmeseydi ESKİ sahibin bildirimi
    YENİ sahibin telefonuna düşerdi; bu bir gizlilik sızıntısıdır.
    """
    await db.execute(
        """
        INSERT INTO device_tokens (token, subject_id, platform)
        VALUES ($1, $2, $3)
        ON CONFLICT (token) DO UPDATE SET
            subject_id   = EXCLUDED.subject_id,
            platform     = EXCLUDED.platform,
            last_seen_at = now()
        """,
        token, subject_id, platform,
    )


async def tokens_for(db: DB, subject_id: UUID) -> list[str]:
    """Bir hesabın tüm cihazları. Push Worker'ın internal uçtan aldığı liste."""
    rows = await db.fetch(
        "SELECT token FROM device_tokens WHERE subject_id = $1 ORDER BY last_seen_at DESC",
        subject_id,
    )
    return [r["token"] for r in rows]


async def delete_token(db: DB, token: str, subject_id: UUID) -> bool:
    """Çıkışta jetonu siler. subject_id KOŞULU ŞART: aksi hâlde bir kullanıcı
    başkasının jetonunu silip onu bildirimsiz bırakabilirdi."""
    sonuc = await db.execute(
        "DELETE FROM device_tokens WHERE token = $1 AND subject_id = $2", token, subject_id,
    )
    return sonuc.endswith("1")


async def delete_dead_tokens(db: DB, tokens: list[str]) -> int:
    """FCM'in "bu jeton artık geçersiz" dediği cihazları siler.

    Uygulama silinince FCM jetonu ölür ama tabloda kalır; temizlenmezse her bildirimde
    boşuna denenir ve zamanla tablo ölü satırlarla dolar. FCM zaten hangi jetonun
    geçersiz olduğunu söylüyor — tek yapılması gereken ona inanmak."""
    if not tokens:
        return 0
    sonuc = await db.execute("DELETE FROM device_tokens WHERE token = ANY($1::text[])", tokens)
    return int(sonuc.split()[-1]) if sonuc else 0
