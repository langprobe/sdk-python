"""Offline OTLP test harness.

Lets a test attach an in-memory span exporter to the provider ``init()``
builds (so no network, no keys) and assert that the exported spans form a valid
langprobe trace tree: one root, every span kind within the server's 13-kind
set, LLM spans carrying a model + token counts.

This is the ``lands a correct trace tree`` acceptance check from A2, exercised
against synthetic OpenInference spans today and against recorded per-framework
cassettes once those are added.
"""

from __future__ import annotations

from typing import Any

from langprobe import otel

# OpenInference semantic-convention keys the instrumentors emit.
OI_SPAN_KIND = "openinference.span.kind"
LLM_MODEL = "llm.model_name"
TOKEN_PROMPT = "llm.token_count.prompt"
TOKEN_COMPLETION = "llm.token_count.completion"
TOKEN_TOTAL = "llm.token_count.total"

# The server's RunKind literal (schemas.py) — the SDK must emit/tolerate these.
RUN_KINDS = frozenset(
    {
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
    }
)


def install_memory_exporter(monkeypatch: Any) -> Any:
    """Point ``init()``'s exporter at an in-memory sink; return the sink."""
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    monkeypatch.setattr(otel, "_build_exporter", lambda *a, **k: exporter)
    return exporter


def span_kind(span: Any) -> str | None:
    kind = span.attributes.get(OI_SPAN_KIND)
    return kind.lower() if isinstance(kind, str) else None


def assert_valid_trace_tree(spans: Any, *, expect_llm_model: str | None = None) -> None:
    assert spans, "no spans were exported"

    roots = [s for s in spans if s.parent is None]
    assert len(roots) == 1, f"expected exactly one root span, got {len(roots)}"

    for s in spans:
        kind = span_kind(s)
        if kind is not None:
            assert kind in RUN_KINDS, f"span {s.name!r} has unknown kind {kind!r}"

    llm_spans = [s for s in spans if span_kind(s) == "llm"]
    for s in llm_spans:
        assert s.attributes.get(LLM_MODEL), f"llm span {s.name!r} missing model"
        assert s.attributes.get(TOKEN_TOTAL) is not None, (
            f"llm span {s.name!r} missing token counts"
        )

    if expect_llm_model is not None:
        models = {s.attributes.get(LLM_MODEL) for s in llm_spans}
        assert expect_llm_model in models, (
            f"expected an llm span for model {expect_llm_model!r}, saw {models}"
        )
