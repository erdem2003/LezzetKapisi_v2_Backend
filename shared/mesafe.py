"""Kullanıcıya gösterilen mesafe metni (hata mesajlarında)."""


def mesafe_yazi(metre: float) -> str:
    """1 km altında metre, üstünde km: "~850 m" / "~3,4 km" / "~335 km".

    Önceden her yerde `int(m)` yazılıyordu; uzaktan katılma denemesinde mesaj
    "~335341 m" diyordu (telefon testinde görüldü)."""
    if metre < 1000:
        return f"{int(round(metre))} m"
    km = metre / 1000
    return f"{km:.1f} km".replace(".", ",") if km < 10 else f"{int(round(km))} km"


def saat_bulunma_eki(saat: str) -> str:
    """"HH:MM" okunuşuna göre bulunma eki: 15:00 → "te" (on beşte), 14:30 → "da", 12:00 → "de".

    Mesajlarda sabit "'de" yazılıyordu ("15:00'de doldu" — doğrusu "15:00'te")."""
    sa, _, dk = saat.partition(":")
    sayi = int(dk) if dk and int(dk) != 0 else int(sa)
    birler = ("da", "de", "de", "te", "te", "te", "da", "de", "de", "da")   # sıfır … dokuz
    onlar = ("", "da", "de", "da", "ta", "de")                               # on … elli
    return birler[sayi % 10] if sayi % 10 != 0 or sayi == 0 else onlar[sayi // 10]
