"""
#55 Dağıtık iz (OpenTelemetry → Jaeger) — hafiza/faz4.md #55, chef-v2.md §21 kararı.

NEDEN Prometheus (#41) yetmiyor: Prometheus "menu servisinin p95'i 800 ms" der; bir isteğin
gateway → chatbot → business → menu zincirinde NEREDE beklediğini söyleyemez. OTel her isteğe bir
trace kimliği verir; httpx enstrümantasyonu `traceparent` başlığını iç uç çağrılarına taşır,
Jaeger'da tek isteğin tüm servislerdeki adımları tek zaman çizgisinde görünür.

AÇIK DEĞİLSE HİÇBİR ŞEY YAPMAZ: `OTEL_EXPORTER_OTLP_ENDPOINT` tanımlı değilse no-op. Karar
(2026-10-09): RAM dar, Jaeger `--profile tracing` arkasında; profil kapalıyken servisler iz
üretmez, ek maliyet sıfır. Paketler yüklü değilse de no-op (uyarı loglanır, servis açılır).

Kapsam dışı (bilinçli): Redis Streams üzerinden worker'a geçen olaylar izlenmez — mesaja
`traceparent` alanı eklemek her event sözleşmesine dokunmak demek; iz HTTP zincirinde biter.
"""

import logging
import os

log = logging.getLogger("izleme")

# Sağlık ve metrik uçları iz üretmesin (her 30 sn'de bir healthcheck Jaeger'ı doldururdu).
_HARIC = "health,ready,metrics"
_kuruldu = False


def kur(app, servis: str) -> bool:
    """FastAPI uygulamasına OTel izini bağlar. Döner: iz açık mı."""
    global _kuruldu
    uc = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not uc:
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as e:
        log.warning("OTEL_EXPORTER_OTLP_ENDPOINT tanimli ama paketler yok, iz kapali: %s", e)
        return False
    if not _kuruldu:
        saglayici = TracerProvider(resource=Resource.create({"service.name": f"lezzet-{servis}"}))
        saglayici.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{uc.rstrip('/')}/v1/traces")))
        trace.set_tracer_provider(saglayici)
        # Giden httpx çağrılarına traceparent ekler: chatbot → business/menu, auth → user ... zinciri.
        HTTPXClientInstrumentor().instrument()
        _kuruldu = True
    FastAPIInstrumentor.instrument_app(app, excluded_urls=_HARIC)
    log.info("OpenTelemetry izi acik: servis=%s uc=%s", servis, uc)
    return True
