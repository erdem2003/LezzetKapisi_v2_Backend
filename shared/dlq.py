"""
DLQ (ölü mektup kuyruğu) işlemleri — tek kaynak.

İki kullanıcı: `scripts/dlq.py` (terminal, senkron redis) ve admin paneli
(`/auth/admin/sistem`, `/auth/admin/dlq/*`, asenkron redis). Stream listesi ve
"hangi kayıt yeniden denenebilir" kuralı burada, ikisi aynı cevabı versin.

Yeniden deneme: DLQ kaydının dlq_* teşhis alanları atılır, iş ORİJİNAL stream'e yeniden
bırakılır (tüketicisi normal akışla alır), DLQ'dan silinir. Maskelenmiş alanı (`***`)
olan iş yeniden denenmez: consumer.maskele sırları DLQ'ya yazmıyor, ör. doğrulama
kodu zaten yok — o iş yeniden bırakılırsa bozuk veriyle aynı hatayı verir.
"""

from shared.event_bus import (
    STREAM_ACCOUNT_DELETED,
    STREAM_AUDIT,
    STREAM_COMMENT,
    STREAM_MAIL,
    STREAM_MAXLEN,
    STREAM_PRICE,
    STREAM_PUSH,
    STREAM_STAR,
    dlq_name,
)

ANA_STREAMLER = (STREAM_MAIL, STREAM_STAR, STREAM_PRICE, STREAM_COMMENT,
                 STREAM_ACCOUNT_DELETED, STREAM_PUSH, STREAM_AUDIT)
MASKE = "***"


def is_alanlari(kayit: dict) -> dict:
    """DLQ kaydından orijinal iş alanları (dlq_* teşhis alanları hariç)."""
    return {k: v for k, v in kayit.items() if not k.startswith("dlq_")}


def yeniden_denenebilir(kayit: dict) -> bool:
    return MASKE not in is_alanlari(kayit).values()


def gecerli_stream(stream: str) -> str:
    """Yalnız bilinen ana stream adları kabul edilir (keyfi Redis anahtarına dokunulmasın)."""
    if stream not in ANA_STREAMLER:
        raise ValueError(f"bilinmeyen stream: {stream}")
    return stream


async def ozet(r) -> list[dict]:
    """Her stream için: uzunluk, consumer group'larda bekleyen (işlenmemiş+ACK'siz), DLQ adedi."""
    cikti = []
    for stream in ANA_STREAMLER:
        bekleyen = 0
        try:
            for g in await r.xinfo_groups(stream):
                bekleyen += int(g.get("pending", 0)) + int(g.get("lag") or 0)
        except Exception:
            pass                                       # stream henüz yok → grup da yok
        cikti.append({
            "stream": stream,
            "uzunluk": await r.xlen(stream),
            "bekleyen": bekleyen,
            "dlq": await r.xlen(dlq_name(stream)),
        })
    return cikti


async def listele(r, stream: str, adet: int = 20) -> list[dict]:
    kayitlar = await r.xrevrange(dlq_name(gecerli_stream(stream)), count=adet)
    return [
        {
            "id": msg_id,
            "zaman": alanlar.get("dlq_zaman"),
            "deneme": alanlar.get("dlq_deneme"),
            "hata": alanlar.get("dlq_hata"),
            "tur": alanlar.get("type"),
            "yeniden_denenebilir": yeniden_denenebilir(alanlar),
        }
        for msg_id, alanlar in kayitlar
    ]


async def yeniden_dene(r, stream: str) -> dict:
    """Denenebilir kayıtları ana stream'e geri bırakır; denenemeyenler DLQ'da kalır."""
    dlq = dlq_name(gecerli_stream(stream))
    tasinan = atlanan = 0
    for msg_id, alanlar in await r.xrange(dlq, count=1000):
        if not yeniden_denenebilir(alanlar):
            atlanan += 1
            continue
        await r.xadd(stream, is_alanlari(alanlar), maxlen=STREAM_MAXLEN, approximate=True)
        await r.xdel(dlq, msg_id)
        tasinan += 1
    return {"tasinan": tasinan, "atlanan": atlanan}


async def temizle(r, stream: str) -> int:
    dlq = dlq_name(gecerli_stream(stream))
    adet = await r.xlen(dlq)
    await r.delete(dlq)
    return adet
