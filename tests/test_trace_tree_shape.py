"""A2 — the init() -> OTLP -> correct-trace-tree path, exercised offline.

Uses a synthetic OpenInference span tree (an agent root with an LLM child) so
CI needs no framework, no provider keys, and no network — while still asserting
the span shape the examples' recorded cassettes will assert once added.
"""

from __future__ import annotations

import pytest

import langprobe
from otlp_harness import (
    LLM_MODEL,
    OI_SPAN_KIND,
    RUN_KINDS,
    TOKEN_COMPLETION,
    TOKEN_PROMPT,
    TOKEN_TOTAL,
    assert_valid_trace_tree,
    install_memory_exporter,
)


def _emit_agent_llm_tree(provider):
    tracer = provider.get_tracer("example")
    with tracer.start_as_current_span("agent", attributes={OI_SPAN_KIND: "AGENT"}):
        with tracer.start_as_current_span(
            "chat",
            attributes={
                OI_SPAN_KIND: "LLM",
                LLM_MODEL: "gpt-4o-mini",
                TOKEN_PROMPT: 12,
                TOKEN_COMPLETION: 8,
                TOKEN_TOTAL: 20,
            },
        ):
            pass
    provider.force_flush()


def test_init_provider_exports_a_valid_oi_trace_tree(monkeypatch):
    exporter = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    _emit_agent_llm_tree(provider)

    assert_valid_trace_tree(
        exporter.get_finished_spans(), expect_llm_model="gpt-4o-mini"
    )


def test_all_thirteen_server_kinds_validate(monkeypatch):
    exporter = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("example")
    with tracer.start_as_current_span("root", attributes={OI_SPAN_KIND: "CHAIN"}):
        for kind in sorted(RUN_KINDS):
            attributes = {OI_SPAN_KIND: kind.upper()}
            if kind == "llm":
                attributes.update(
                    {LLM_MODEL: "gpt-4o-mini", TOKEN_TOTAL: 3, TOKEN_PROMPT: 2}
                )
            with tracer.start_as_current_span(kind, attributes=attributes):
                pass
    provider.force_flush()

    # every one of the 13 server kinds is tolerated (no assertion raised)
    assert_valid_trace_tree(exporter.get_finished_spans())


def test_harness_rejects_unknown_span_kind(monkeypatch):
    exporter = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("example")
    with tracer.start_as_current_span("root", attributes={OI_SPAN_KIND: "TELEPORT"}):
        pass
    provider.force_flush()

    with pytest.raises(AssertionError, match="unknown kind"):
        assert_valid_trace_tree(exporter.get_finished_spans())


def test_harness_rejects_multiple_roots(monkeypatch):
    exporter = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("example")
    with tracer.start_as_current_span("root-a", attributes={OI_SPAN_KIND: "CHAIN"}):
        pass
    with tracer.start_as_current_span("root-b", attributes={OI_SPAN_KIND: "CHAIN"}):
        pass
    provider.force_flush()

    with pytest.raises(AssertionError, match="one root"):
        assert_valid_trace_tree(exporter.get_finished_spans())
