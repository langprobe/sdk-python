"""Write-envelope parity with the server's ingest schema.

The SDK's IngestRun/IngestSpan must carry the fields the server's RunIngest/
SpanIngest read (schemas.py), including the object-store refs for large
payloads. Missing fields silently drop data the server would otherwise persist.
"""

from __future__ import annotations

from langprobe._serialize import to_jsonable
from langprobe.models import IngestRun, IngestSpan

# The server's RunKind literal (13 kinds).
RUN_KINDS = [
    "llm",
    "chain",
    "tool",
    "agent",
    "retriever",
    "embedding",
    "parser",
    "workflow",
    "task",
    "guardrail",
    "evaluator",
    "reranker",
]


def test_span_carries_object_store_refs():
    span = IngestSpan(
        span_id="s",
        run_id="r",
        name="n",
        kind="llm",
        inputs_obj_ref="langprobe-attachment://abc",
        outputs_obj_ref="s3://bucket/out",
    )
    out = to_jsonable(span)
    assert out["inputs_obj_ref"] == "langprobe-attachment://abc"
    assert out["outputs_obj_ref"] == "s3://bucket/out"


def test_run_carries_object_store_refs():
    run = IngestRun(
        run_id="r",
        name="n",
        kind="chain",
        inputs_obj_ref="ref-in",
        outputs_obj_ref="ref-out",
    )
    out = to_jsonable(run)
    assert out["inputs_obj_ref"] == "ref-in"
    assert out["outputs_obj_ref"] == "ref-out"


def test_object_refs_absent_when_unset():
    out = to_jsonable(IngestSpan(span_id="s", run_id="r", name="n", kind="tool"))
    assert "inputs_obj_ref" not in out  # None is stripped from the wire payload
    assert "outputs_obj_ref" not in out


def test_all_thirteen_server_kinds_are_accepted():
    for kind in RUN_KINDS:
        IngestSpan(span_id="s", run_id="r", name="n", kind=kind)
        IngestRun(run_id="r", name="n", kind=kind)
