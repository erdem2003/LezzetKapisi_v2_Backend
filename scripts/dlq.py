"""
DLQ inceleme aracı — ölü mektup kuyruğunda ne birikmiş, bakmak için.

DLQ'nun tek anlamı İNCELENMESİDİR: bakılmayan bir DLQ, işi silmekle aynı şeydir.
Bu yüzden C3'ün parçası olarak geliyor.

Kullanım (proje kökünden):
    python -m scripts.dlq                      # tüm DLQ'ların doluluk sayısı
    python -m scripts.dlq stream:mail          # o DLQ'daki işleri dök (son 20)
    python -m scripts.dlq stream:mail 100      # son 100 kaydı dök
    python -m scripts.dlq --temizle stream:mail   # o DLQ'yu boşalt (onay ister)

Not: bu araç kuyruğu OKUR. Bir işi düzeltip tekrar işletmek istersen, hatayı
giderdikten sonra ilgili servisin ucundan yeniden tetiklemek (ör. /auth/resend)
en temiz yoldur; DLQ kaydı sana neyin/niçin takıldığını söyler.
"""

import sys

import redis

from shared.config import BaseConfig
from shared.event_bus import (
    STREAM_COMMENT,
    STREAM_MAIL,
    STREAM_PRICE,
    STREAM_STAR,
    dlq_name,
)

ANA_STREAMLER = (STREAM_MAIL, STREAM_STAR, STREAM_PRICE, STREAM_COMMENT)


def _baglan() -> redis.Redis:
    return redis.from_url(BaseConfig.redis_queue_url, decode_responses=True)


def ozet(r: redis.Redis) -> None:
    """Her DLQ'da kaç iş var? (XLEN)"""
    print(f"{'DLQ':<28} {'ADET':>6}")
    print("-" * 36)
    toplam = 0
    for stream in ANA_STREAMLER:
        dlq = dlq_name(stream)
        adet = r.xlen(dlq)          # olmayan stream için 0
        toplam += adet
        print(f"{dlq:<28} {adet:>6}")
    print("-" * 36)
    print(f"{'TOPLAM':<28} {toplam:>6}")
    if toplam:
        print("\nAyrıntı için:  python -m scripts.dlq <stream-adi>")


def dok(r: redis.Redis, stream: str, adet: int) -> None:
    """Bir DLQ'daki son N kaydı okunur biçimde yazdırır."""
    dlq = dlq_name(stream) if not stream.endswith(":dlq") else stream
    kayitlar = r.xrevrange(dlq, count=adet)
    if not kayitlar:
        print(f"{dlq} boş.")
        return

    print(f"{dlq} — son {len(kayitlar)} kayıt (en yeni önce)\n")
    for msg_id, alanlar in kayitlar:
        print(f"  [{msg_id}]")
        print(f"    zaman   : {alanlar.get('dlq_zaman', '?')}")
        print(f"    deneme  : {alanlar.get('dlq_deneme', '?')}")
        print(f"    hata    : {alanlar.get('dlq_hata', '?')}")
        is_alanlari = {k: v for k, v in alanlar.items() if not k.startswith("dlq_")}
        print(f"    is      : {is_alanlari}")
        print()


def temizle(r: redis.Redis, stream: str) -> None:
    dlq = dlq_name(stream) if not stream.endswith(":dlq") else stream
    adet = r.xlen(dlq)
    if not adet:
        print(f"{dlq} zaten boş.")
        return
    onay = input(f"{dlq} içindeki {adet} kayıt SİLİNECEK. Emin misin? (evet/hayir): ")
    if onay.strip().lower() != "evet":
        print("Vazgeçildi.")
        return
    r.delete(dlq)
    print(f"{dlq} silindi ({adet} kayıt).")


def main(argv: list[str]) -> int:
    r = _baglan()

    if argv and argv[0] == "--temizle":
        if len(argv) < 2:
            print("Kullanım: python -m scripts.dlq --temizle <stream-adi>")
            return 1
        temizle(r, argv[1])
        return 0

    if not argv:
        ozet(r)
        return 0

    adet = int(argv[1]) if len(argv) > 1 else 20
    dok(r, argv[0], adet)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
