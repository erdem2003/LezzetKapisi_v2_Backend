"""
Message servisi — F1 iskelet testleri.

Neyi sınıyoruz: servis ayağa kalkıyor mu, message_db'ye bağlanabiliyor mu ve
migration'lar gerçekten uygulandı mı. Şema testi, sonraki fazlarda yazılacak
arkadaşlık/sohbet testlerinin üzerinde duracağı zemindir: tablo adı ya da kısıt
sessizce değişirse burada patlar, iş mantığı testlerinde değil.
"""

import pytest


async def test_health_ve_ready(message_client):
    """Liveness süreci, readiness veritabanını sorar — ikisi de yeşil olmalı."""
    h = await message_client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    r = await message_client.get("/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "ready"


@pytest.mark.parametrize(
    "tablo",
    [
        "friend_requests", "friendships", "ignored_requesters",
        "conversations", "messages", "conversation_reads",
        "business_blocks", "message_reports",
    ],
)
async def test_tablolar_olusmus(message_client, tablo):
    """Sekiz tablonun sekizi de migration'la geldi mi?"""
    from services.message.db import get_pool

    var = await get_pool().fetchval("SELECT to_regclass($1) IS NOT NULL", tablo)
    assert var is True, f"{tablo} tablosu yok"


async def test_arkadaslik_cifti_sirali_tutulur(message_client):
    """friendships'te çift DAİMA sıralı: user_low < user_high.

    Ters sırayla yazmayı denemek CHECK'e takılmalı — aksi hâlde aynı arkadaşlık
    iki farklı satırla iki kez var olabilir ve 'arkadaş mıyız' sorusu ikiye bölünür.
    """
    import asyncpg
    from services.message.db import get_pool

    dusuk = "11111111-1111-1111-1111-111111111111"
    yuksek = "22222222-2222-2222-2222-222222222222"

    with pytest.raises(asyncpg.exceptions.CheckViolationError):
        await get_pool().execute(
            "INSERT INTO friendships (user_low, user_high) VALUES ($1, $2)",
            yuksek, dusuk,       # ters sıra: büyük olan önce
        )


async def test_ayni_kisiye_iki_bekleyen_istek_olamaz(message_client):
    """Kısmi UNIQUE indeks: 'pending' iken ikinci istek yazılamaz.

    Reddedilmiş bir istek ise saklanır ve yeni istek yazılabilir — bu yüzden
    indeks kısmi (WHERE status = 'pending'), tam değil.
    """
    import asyncpg
    from services.message.db import get_pool

    a = "33333333-3333-3333-3333-333333333333"
    b = "44444444-4444-4444-4444-444444444444"
    pool = get_pool()

    await pool.execute("INSERT INTO friend_requests (from_user, to_user) VALUES ($1, $2)", a, b)
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        await pool.execute("INSERT INTO friend_requests (from_user, to_user) VALUES ($1, $2)", a, b)

    # Reddedilince aynı çift yeniden istek gönderebilmeli.
    await pool.execute("UPDATE friend_requests SET status = 'rejected' WHERE from_user = $1", a)
    await pool.execute("INSERT INTO friend_requests (from_user, to_user) VALUES ($1, $2)", a, b)


async def test_isletme_sohbeti_ikinci_kez_acilamaz(message_client):
    """Aynı kullanıcı + aynı işletme için tek sohbet (kısmi UNIQUE indeks)."""
    import asyncpg
    from services.message.db import get_pool

    kullanici = "55555555-5555-5555-5555-555555555555"
    isletme = "66666666-6666-6666-6666-666666666666"
    pool = get_pool()

    await pool.execute(
        "INSERT INTO conversations (kind, user_low, business_id) VALUES ('business', $1, $2)",
        kullanici, isletme,
    )
    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        await pool.execute(
            "INSERT INTO conversations (kind, user_low, business_id) VALUES ('business', $1, $2)",
            kullanici, isletme,
        )
