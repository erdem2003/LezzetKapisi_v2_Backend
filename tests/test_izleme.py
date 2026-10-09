"""#55 OpenTelemetry (shared/izleme.py): adres yoksa no-op; varsa FastAPI'ye bağlanır."""

from fastapi import FastAPI

from shared import izleme


def test_adres_yoksa_iz_kapali(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    app = FastAPI()
    assert izleme.kur(app, "deneme") is False
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "   ")
    assert izleme.kur(app, "deneme") is False


def test_adres_varsa_uygulamaya_baglanir(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")   # kimse dinlemiyor: ihracat sessizce düşer
    app = FastAPI()
    assert izleme.kur(app, "deneme") is True
    assert getattr(app, "_is_instrumented_by_opentelemetry", False)
