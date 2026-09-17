"""OpenTelemetry tracing -- exports spans over OTLP/HTTP to the shared
Tin360 OTel Collector -> Jaeger pipeline (a separate host, not run by this
service). One TracerProvider, created once here and never re-created per
call/request -- individual modules import get_tracer() and start spans
against the already-registered provider.

Tracing is entirely optional: if OTEL_EXPORTER_OTLP_ENDPOINT isn't set,
init_tracing() leaves the SDK's default no-op provider in place instead of
wiring up an exporter, so a deployment that hasn't configured the endpoint
yet (or is running locally/in tests) behaves exactly as it did before this
module existed. The business service must never depend on Jaeger/the
Collector being reachable -- see BatchSpanProcessor's own background
export/retry behavior, which already keeps a slow or unreachable collector
from blocking application code; nothing here adds further coupling.
"""

import logging
import threading

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from settings import Config

log = logging.getLogger("story_api.tracing")

_initialized = False


def init_tracing() -> None:
    """Idempotent -- safe to call more than once (e.g. import order isn't
    guaranteed across modules); only the first call does anything. Must run
    before instrument_app()/instrument_libraries() and before any module
    calls get_tracer() and expects a real (non-no-op) span."""
    global _initialized
    if _initialized:
        return
    _initialized = True

    if not Config.OTEL_EXPORTER_OTLP_ENDPOINT:
        log.info(
            "tracing disabled: OTEL_EXPORTER_OTLP_ENDPOINT is not set"
        )
        return

    resource = Resource.create(
        {
            "service.name": Config.OTEL_SERVICE_NAME,
            "service.namespace": "vin360",
            "deployment.environment": Config.APP_ENV,
        }
    )
    # The integration ticket specified an `X-Otel-Token` header, but the
    # live collector at OTEL_EXPORTER_OTLP_ENDPOINT actually rejects that
    # (401 "missing or empty authorization header: Authorization") and
    # requires standard Bearer auth instead -- confirmed directly against
    # the real endpoint with the real token (2026-09-17) before settling on
    # this. If the collector's auth requirement ever changes, this is the
    # one line to update.
    headers = {"Authorization": f"Bearer {Config.OTEL_TOKEN}"} if Config.OTEL_TOKEN else {}

    try:
        exporter = OTLPSpanExporter(
            endpoint=Config.OTEL_EXPORTER_OTLP_ENDPOINT, headers=headers
        )
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
    except Exception:
        # Never let a misconfigured/unreachable collector block startup --
        # worst case, spans go to the SDK's default no-op provider (already
        # in place, since set_tracer_provider above never ran) and the
        # service starts up exactly as if tracing were disabled.
        log.warning(
            "failed to initialize OTLP exporter -- tracing stays disabled",
            exc_info=True,
        )
        return

    log.info(
        "tracing enabled: service.name=%s endpoint=%s",
        Config.OTEL_SERVICE_NAME,
        Config.OTEL_EXPORTER_OTLP_ENDPOINT,
    )


def get_tracer(instrumenting_module_name: str):
    """Use the module's own __name__ as instrumenting_module_name, same
    convention as logging.getLogger(__name__) -- it's how Jaeger/the
    Collector distinguish which part of the service emitted a span, even
    though every span still rolls up under this one service.name."""
    return trace.get_tracer(instrumenting_module_name)


def instrument_app(app) -> None:
    """Call once, right after the FastAPI app object is constructed --
    wires up a request span (with route, method, status_code) per incoming
    HTTP request. A no-op if tracing was never enabled (instrumenting an
    app under the default no-op provider is harmless)."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app)


def start_traced_thread(target, *args, daemon=True, **kwargs):
    """threading.Thread does not carry the calling thread's OTel context
    into the new thread (unlike asyncio.to_thread, which does) -- a span
    started inside a plain background thread comes up parentless/as a new
    trace even when the thread was spawned from inside an active one. Use
    this in place of threading.Thread(target=..., daemon=...).start()
    wherever the background work (a poller, a fire-and-forget upload) should
    stay part of the same trace as whatever kicked it off."""
    caller_context = otel_context.get_current()

    def _run():
        token = otel_context.attach(caller_context)
        try:
            target(*args, **kwargs)
        finally:
            otel_context.detach(token)

    thread = threading.Thread(target=_run, daemon=daemon)
    thread.start()
    return thread


def instrument_libraries() -> None:
    """Call once at startup, before any outbound `requests` call or
    pymongo query the service will make -- patches both libraries to
    create a span per outgoing HTTP call / DB command. Safe to call even
    when tracing is disabled (spans just go to the no-op provider)."""
    from opentelemetry.instrumentation.pymongo import PymongoInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor

    RequestsInstrumentor().instrument()
    PymongoInstrumentor().instrument()
