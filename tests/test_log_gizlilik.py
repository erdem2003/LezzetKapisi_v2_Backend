"""
KVKK (test raporu 2026-11-24) — erişim logu konumu (sorgu dizesini) yazmamalı.
"""

import logging

from shared.logging_setup import _SorguDizesiniSil


def _kayit(yol: str) -> logging.LogRecord:
    # uvicorn.access kaydının biçimi: (istemci, metot, tam_yol, http_sürümü, durum)
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d', ("10.0.0.1:5000", "GET", yol, "1.1", 200), None,
    )


def test_sorgu_dizesi_logdan_cikarilir():
    kayit = _kayit("/business-api/campaigns/yakinimda?lat=41.55&lng=32.29&radius_m=1000")
    assert _SorguDizesiniSil().filter(kayit) is True
    mesaj = kayit.getMessage()
    assert "lat=" not in mesaj and "lng=" not in mesaj
    assert "/business-api/campaigns/yakinimda" in mesaj


def test_sorgusuz_yol_degismez():
    kayit = _kayit("/business-api/businesses/abc")
    _SorguDizesiniSil().filter(kayit)
    assert kayit.getMessage() == '10.0.0.1:5000 - "GET /business-api/businesses/abc HTTP/1.1" 200'
