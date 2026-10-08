"""Hata mesajlarındaki mesafe metni: kısa mesafe metre, uzun mesafe km."""

from shared.mesafe import mesafe_yazi


def test_mesafe_yazi_birimleri():
    assert mesafe_yazi(149.6) == "150 m"
    assert mesafe_yazi(3420) == "3,4 km"
    assert mesafe_yazi(335341) == "335 km"     # telefon testinde "~335341 m" görünüyordu


def test_saat_bulunma_eki():
    from shared.mesafe import saat_bulunma_eki
    assert saat_bulunma_eki("15:00") == "te"     # "15:00'de doldu" yazıyordu
    assert saat_bulunma_eki("14:30") == "da"
    assert saat_bulunma_eki("18:00") == "de"
    assert saat_bulunma_eki("12:40") == "ta"
