"""Content-free OpenTelemetry spans; optional Application Insights export."""
import logging
import os
from contextlib import contextmanager
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_provider=None
log=logging.getLogger(__name__)


def configure_tracing():
    global _provider
    if _provider is not None:
        return
    os.environ['OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT']='false'
    _provider=TracerProvider(resource=Resource.create({'service.name':'hygge-support'}))
    connection=os.getenv('APPLICATIONINSIGHTS_CONNECTION_STRING')
    if connection:
        from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
        _provider.add_span_processor(BatchSpanProcessor(AzureMonitorTraceExporter(connection_string=connection)))
    trace.set_tracer_provider(_provider)


@contextmanager
def span(name,**attributes):
    # Deliberately disable automatic exception recording: SDK exception text can contain input.
    tracer=trace.get_tracer('hygge-support')
    with tracer.start_as_current_span(name,attributes=attributes,record_exception=False,set_status_on_exception=False) as current:
        try:
            yield current
        except Exception as exc:
            current.set_attribute('error.type',type(exc).__name__)
            current.set_status(trace.Status(trace.StatusCode.ERROR))
            raise


def trace_id():
    return format(trace.get_current_span().get_span_context().trace_id,'032x')
