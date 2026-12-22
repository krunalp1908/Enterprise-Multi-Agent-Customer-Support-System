import unittest
from unittest.mock import patch

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from app.observability import configure_tracing, traced


class ObservabilityTests(unittest.TestCase):
    def test_traced_records_operation_and_safe_route_attribute(self) -> None:
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        @traced("customer_support.test")
        def operation() -> dict[str, str]:
            return {
                "route": "order",
                "response": "private customer message",
            }

        try:
            with patch(
                "app.observability.trace.get_tracer",
                return_value=provider.get_tracer("test"),
            ):
                self.assertEqual(operation()["route"], "order")

            span = exporter.get_finished_spans()[0]
            self.assertEqual(span.name, "customer_support.test")
            self.assertEqual(span.attributes["support.route"], "order")
            self.assertNotIn("response", span.attributes)
            self.assertNotIn("private customer message", str(span.attributes))
        finally:
            provider.shutdown()

    def test_traced_marks_errors_without_capturing_exception_text(self) -> None:
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        @traced("customer_support.test_error")
        def operation() -> None:
            raise RuntimeError("sensitive error text")

        try:
            with patch(
                "app.observability.trace.get_tracer",
                return_value=provider.get_tracer("test"),
            ):
                with self.assertRaisesRegex(RuntimeError, "sensitive error text"):
                    operation()

            span = exporter.get_finished_spans()[0]
            self.assertEqual(span.status.status_code.name, "ERROR")
            self.assertEqual(span.attributes["exception.type"], "RuntimeError")
            self.assertNotIn("sensitive error text", str(span.attributes))
            self.assertEqual(span.events, ())
        finally:
            provider.shutdown()

    def test_tracing_can_be_disabled_with_standard_otel_environment_variable(self) -> None:
        with (
            patch.dict("os.environ", {"OTEL_SDK_DISABLED": "true"}),
            patch("app.observability.OTLPSpanExporter") as exporter,
        ):
            configure_tracing("http://localhost:4318", "test-service")

        exporter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
