"""Ships application logs to the central telemetry hub over OTLP/HTTP.

Traces already leave through svn-obskit (OBSKIT_OTLP_ENDPOINT); the SDK has no
OTLP log exporter, so this attaches one to the root logger. Inert unless
OTEL_EXPORTER_OTLP_ENDPOINT is set and OTEL_LOGS_EXPORTER is not "none", so
nothing changes for a service without a hub.

Rules kept here (hub contract):
- the hub indexes only service_name / instance_id / level / environment, which
  come from the resource (OTEL_SERVICE_NAME, OTEL_RESOURCE_ATTRIBUTES);
- job_id, workflow_id, workflow_run_id, step_id, worker_id travel as LOG
  ATTRIBUTES, never as resource attributes;
- export is a background batch with a short timeout: a slow or dead hub drops
  logs, it never blocks or crashes a request;
- the token comes from OTEL_EXPORTER_OTLP_HEADERS and is never logged.
"""

import logging
import os

logger = logging.getLogger(__name__)

_MARK = "_otlp_log_handler"
# Correlation ids copied from the obskit execution context onto each record.
_CONTEXT_ATTRIBUTES = (
    "job_id",
    "workflow_id",
    "workflow_run_id",
    "step_id",
    "worker_id",
)


class _ContextAttributes(logging.Filter):
    """Copies obskit correlation ids (set by its ContextFilter) onto the record
    so the OTel handler exports them as log attributes."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = getattr(record, "obskit", None) or {}
        for key in _CONTEXT_ATTRIBUTES:
            value = context.get(key)
            if value and not hasattr(record, key):
                setattr(record, key, value)
        return True


def enabled() -> bool:
    return bool(
        os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        and os.environ.get("OTEL_LOGS_EXPORTER", "otlp").lower() == "otlp"
    )


def setup(level: int = logging.INFO):
    """Attach the OTLP log handler to the root logger (once). Returns the
    LoggerProvider, or None when disabled or when setup failed."""
    root = logging.getLogger()
    if any(getattr(h, _MARK, False) for h in root.handlers):
        return None
    if not enabled():
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http._log_exporter import (
            OTLPLogExporter,
        )
        from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource

        # Resource.create() reads OTEL_SERVICE_NAME / OTEL_RESOURCE_ATTRIBUTES.
        provider = LoggerProvider(resource=Resource.create())
        provider.add_log_record_processor(
            BatchLogRecordProcessor(OTLPLogExporter(timeout=5))
        )
        handler = LoggingHandler(level=level, logger_provider=provider)
        handler.addFilter(_ContextAttributes())
        setattr(handler, _MARK, True)
        root.addHandler(handler)
        # The exporter's own HTTP stack must not feed back into the exporter.
        for noisy in ("urllib3", "opentelemetry"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        return provider
    except Exception:
        logger.warning("otlp logs: setup failed; continuing without it", exc_info=True)
        return None
