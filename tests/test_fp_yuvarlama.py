"""
Test raporu #12 — fiyat/performans değeri kayan nokta artığı taşımamalı.
Mobil Slider 7 yerine 7.000000476837158 gönderiyordu; ortalamalar da bunu taşıyordu.
"""

import pytest
from pydantic import ValidationError

from services.menu.schemas import PricePerformanceRequest


def test_kayan_nokta_artigi_yuvarlanir():
    assert PricePerformanceRequest(price_performance_value=7.000000476837158).price_performance_value == 7.0
    assert PricePerformanceRequest(price_performance_value=2.9999998).price_performance_value == 3.0


def test_yarim_adim_korunur():
    assert PricePerformanceRequest(price_performance_value=7.5).price_performance_value == 7.5


def test_aralik_disi_reddedilir():
    with pytest.raises(ValidationError):
        PricePerformanceRequest(price_performance_value=10.5)
