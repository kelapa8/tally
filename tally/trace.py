"""Future AGI tracing. With FI_API_KEY and FI_SECRET_KEY the spans go to Future AGI; a local JSONL copy is always kept."""
import json, os, pathlib
from contextlib import contextmanager
from opentelemetry import trace as ot
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace import TracerProvider


class LocalFile(SpanExporter):
    def __init__(self, path): self.path = pathlib.Path(path)
    def export(self, spans):
        with self.path.open("a") as f:
            for s in spans:
                f.write(json.dumps({"name": s.name, "id": f"{s.context.span_id:016x}", "parent": f"{s.parent.span_id:016x}" if s.parent else None, "trace": f"{s.context.trace_id:032x}",
                                    "start": s.start_time, "ms": round((s.end_time - s.start_time) / 1e6, 1), "status": s.status.status_code.name, "attributes": dict(s.attributes)}) + "\n")
        return SpanExportResult.SUCCESS


class Tracer:
    def __init__(self, folder):
        self.hosted = bool(os.environ.get("FI_API_KEY") and os.environ.get("FI_SECRET_KEY"))
        if self.hosted:
            from fi_instrumentation import register
            from fi_instrumentation.fi_types import ProjectType
            self.provider = register(project_name="tally", project_type=ProjectType.OBSERVE, verbose=False)
        else: self.provider = TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(LocalFile(pathlib.Path(folder) / "trace.jsonl"))); self.t = self.provider.get_tracer("tally")

    @contextmanager
    def span(self, name, kind, parent=None, **attrs):
        """kind is Future AGI's span kind: AGENT, CHAIN, LLM, TOOL or GUARDRAIL."""
        ctx = ot.set_span_in_context(parent) if parent is not None else None
        with self.t.start_as_current_span(name, context=ctx) as s:
            s.set_attribute("gen_ai.span.kind", kind)
            for k, v in attrs.items(): s.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else json.dumps(v))
            yield s

    def close(self): self.provider.shutdown()


def put(span, **attrs):
    for k, v in attrs.items(): span.set_attribute(k.replace("__", "."), v if isinstance(v, (str, int, float, bool)) else json.dumps(v, default=str))
