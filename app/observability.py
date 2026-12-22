import atexit
import logging
import os
from functools import wraps
from threading import Lock
from typing import Callable, ParamSpec, TypeVar

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode


logger = logging.getLogger(__name__)
_provider: TracerProvider | None = None
_provider_lock = Lock()
P = ParamSpec("P")
R = TypeVar("R")


def configure_tracing(endpoint: str, service_name: str) -> None:
    global _provider

    if os.getenv("OTEL_SDK_DISABLED", "").strip().casefold() == "true":
        logger.info("OpenTelemetry tracing is disabled by OTEL_SDK_DISABLED")
        return

    endpoint = endpoint.strip().rstrip("/")
    if not endpoint:
        logger.info("OpenTelemetry export is disabled; no OTLP endpoint is configured")
        return

    with _provider_lock:
        if _provider is not None:
            return

        traces_endpoint = (
            endpoint
            if endpoint.endswith("/v1/traces")
            else f"{endpoint}/v1/traces"
        )
        provider = TracerProvider(
            resource=Resource.create({SERVICE_NAME: service_name.strip()})
        )
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_endpoint))
        )
        trace.set_tracer_provider(provider)
        _provider = provider
        atexit.register(provider.shutdown)
        logger.info(
            "OpenTelemetry tracing is enabled for service %s",
            service_name.strip(),
        )


def traced(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            tracer = trace.get_tracer("enterprise-multi-agent")
            with tracer.start_as_current_span(
                name,
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                try:
                    result = function(*args, **kwargs)
                except Exception as error:
                    span.set_attribute("exception.type", type(error).__name__)
                    span.set_status(Status(StatusCode.ERROR))
                    raise

                route = (
                    result.get("route")
                    if isinstance(result, dict)
                    else getattr(result, "route", None)
                )
                if isinstance(route, str):
                    span.set_attribute("support.route", route)
                return result

        return wrapper

    return decorate
