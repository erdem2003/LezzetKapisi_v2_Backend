"""
Soru-Cevap (#19) + doğrulanmış sahiplik (#21) + popüler saatler (#20) — ham SQL.

Üçü aynı dosyada çünkü üçü de "işletme sayfasının etrafındaki" küçük işler ve
hiçbiri kendi başına bir repository dosyasını doldurmuyor.
"""

import hashlib
import secrets
from uuid import UUID

import asyncpg

DB = asyncpg.Pool | asyncpg.Connection

# --- #19: Soru-Cevap ---------------------------------------------------------

_Q_COLS = "question_id, business_id, asker_id, question, created_at"
_A_COLS = "answer_id, question_id, answerer_id, is_owner, answer, created_at"


async def ask(db: DB, business_id: UUID, asker_id: UUID, question: str) -> asyncpg.Record:
    return await db.fetchrow(
        f"""INSERT INTO business_questions (business_id, asker_id, question)
            VALUES ($1, $2, $3) RETURNING {_Q_COLS}""",
        business_id, asker_id, question,
    )


async def answer(db: DB, question_id: UUID, answerer_id: UUID, answer: str,
                 is_owner: bool) -> asyncpg.Record | None:
    """Soruya cevap yazar. Soru yoksa None.

    `is_owner` YAZMA ANINDA dondurulur: işletme el değiştirse bile "o gün işletme
    böyle demişti" bilgisi bozulmasın. Sorgu anında hesaplansaydı, geçmiş cevaplar
    yeni sahibin rozetiyle görünürdü."""
    return await db.fetchrow(
        f"""INSERT INTO business_answers (question_id, answerer_id, answer, is_owner)
            SELECT $1, $2, $3, $4
             WHERE EXISTS (SELECT 1 FROM business_questions
                            WHERE question_id = $1 AND status = 'visible')
            RETURNING {_A_COLS}""",
        question_id, answerer_id, answer, is_owner,
    )


async def questions_with_answers(db: DB, business_id: UUID, limit: int,
                                 offset: int) -> list[asyncpg.Record]:
    """Sorular + cevapları TEK SORGUDA (N+1 kırma).

    Cevaplar JSON dizisi olarak gömülüyor: her soru için ayrı sorgu atmak, 20 soruluk
    bir sayfada 21 gidiş-dönüş demekti. `is_owner DESC` → işletme cevabı önce."""
    return await db.fetch(
        f"""
        SELECT q.{', q.'.join(_Q_COLS.split(', '))},
               COALESCE(
                   (SELECT json_agg(json_build_object(
                        'answer_id', a.answer_id, 'answerer_id', a.answerer_id,
                        'is_owner', a.is_owner, 'answer', a.answer,
                        'created_at', a.created_at)
                        ORDER BY a.is_owner DESC, a.created_at)
                      FROM business_answers a WHERE a.question_id = q.question_id),
                   '[]'::json) AS answers
          FROM business_questions q
         WHERE q.business_id = $1 AND q.status = 'visible'
         ORDER BY q.created_at DESC
         LIMIT $2 OFFSET $3
        """,
        business_id, limit, offset,
    )


async def delete_question(db: DB, question_id: UUID, asker_id: UUID) -> bool:
    """Soruyu siler — yalnızca soranı (cevaplar CASCADE ile gider)."""
    sonuc = await db.execute(
        "DELETE FROM business_questions WHERE question_id = $1 AND asker_id = $2",
        question_id, asker_id,
    )
    return sonuc.endswith("1")


# --- #21: Doğrulanmış sahiplik ----------------------------------------------

# Kod ÖMRÜ ve DENEME sınırı: email_verifications ile aynı değerler (tutarlılık).
DOGRULAMA_DAKIKA = 15
MAX_DENEME = 5


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def uret_kod() -> str:
    """6 haneli kod. `secrets` kullanılıyor (`random` DEĞİL): tahmin edilebilir bir
    kod, doğrulamanın tamamını anlamsız kılardı."""
    return f"{secrets.randbelow(1_000_000):06d}"


async def start_verification(db: DB, business_id: UUID, code: str) -> None:
    """Doğrulama kodunu (hash'ini) kaydeder. Yeni kod eskisini EZER — kullanıcı
    "kod gelmedi" deyip tekrar isteyince iki geçerli kod dolaşmasın."""
    await db.execute(
        """
        INSERT INTO business_verifications (business_id, code_hash, expires_at, attempts)
        VALUES ($1, $2, now() + make_interval(mins => $3), 0)
        ON CONFLICT (business_id) DO UPDATE SET
            code_hash  = EXCLUDED.code_hash,
            expires_at = EXCLUDED.expires_at,
            attempts   = 0
        """,
        business_id, _hash(code), DOGRULAMA_DAKIKA,
    )


async def confirm_verification(db: DB, business_id: UUID, code: str) -> str:
    """Kodu doğrular. Döner: 'ok' | 'yanlis' | 'yok' | 'suresi_doldu' | 'cok_deneme'.

    Durum kodu yerine metin dönüyor çünkü router'ın her duruma FARKLI bir mesaj
    vermesi gerekiyor ve bool bunu taşıyamaz.

    Deneme sayacı ARTIRILIYOR: brute-force ile 6 haneli kod 10^6 denemede bulunur;
    5 deneme sınırı bunu pratikte imkânsız kılıyor."""
    async with db.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                "SELECT code_hash, expires_at, attempts FROM business_verifications "
                "WHERE business_id = $1 FOR UPDATE",
                business_id,
            )
            if row is None:
                return "yok"
            if row["attempts"] >= MAX_DENEME:
                return "cok_deneme"

            from datetime import datetime, timezone
            if row["expires_at"] < datetime.now(timezone.utc):
                return "suresi_doldu"

            if row["code_hash"] != _hash(code):
                await conn.execute(
                    "UPDATE business_verifications SET attempts = attempts + 1 "
                    "WHERE business_id = $1",
                    business_id,
                )
                return "yanlis"

            await conn.execute(
                "UPDATE businesses SET verified_at = now(), verify_method = 'email' "
                "WHERE business_id = $1",
                business_id,
            )
            # Kod tek kullanımlık: doğrulandıktan sonra kaydı sil.
            await conn.execute(
                "DELETE FROM business_verifications WHERE business_id = $1", business_id,
            )
    return "ok"


# --- #20: Popüler saatler ----------------------------------------------------


async def record_view(db: DB, business_id: UUID) -> None:
    """Görüntülemeyi gün/saat kovasına ekler.

    ⚠️ KİM olduğu HİÇ yazılmıyor — yalnızca sayaç. Ham tıkları saklamak kullanıcının
    gezinme geçmişini tutmak demekti; KVKK açısından da istemiyoruz.

    Best-effort çağrılır: bu satır patlasa bile işletme sayfası açılmalı."""
    await db.execute(
        """
        INSERT INTO business_view_stats (business_id, dow, hour, views)
        VALUES ($1, EXTRACT(DOW FROM now())::smallint, EXTRACT(HOUR FROM now())::smallint, 1)
        ON CONFLICT (business_id, dow, hour) DO UPDATE SET views = business_view_stats.views + 1
        """,
        business_id,
    )


async def popular_hours(db: DB, business_id: UUID) -> list[dict]:
    """Gün/saat yoğunluğu, 0-100 arasına normalize edilmiş.

    NEDEN NORMALIZE: ham sayı ("47 görüntüleme") kullanıcıya hiçbir şey söylemez ve
    işletmeler arası karşılaştırmayı davet eder. Oysa soru "bu işletme NE ZAMAN
    yoğun" — cevabı görecelidir."""
    rows = await db.fetch(
        "SELECT dow, hour, views FROM business_view_stats WHERE business_id = $1 "
        "ORDER BY dow, hour",
        business_id,
    )
    if not rows:
        return []
    enb = max(r["views"] for r in rows) or 1
    return [
        {"dow": r["dow"], "hour": r["hour"],
         "yogunluk": round(r["views"] * 100 / enb)}
        for r in rows
    ]
