"""B3 — client-side mask + hardening.

The mask runs in the export path (wrapping the exporter) so it covers BOTH
tiers' bytes before they leave the process. Plus the hardening items: drop
rootless junk HTTP spans, and raise OTel's 128-attribute limit so rich LLM
spans are not silently truncated.
"""

from __future__ import annotations

import langprobe
from langprobe.mask import mask_chain, redact_keys, redact_pii
from otlp_harness import OI_SPAN_KIND, install_memory_exporter


# --- pure hook behavior (determinism + no-truncation one-way door) ---------


def test_redact_pii_masks_email():
    hook = redact_pii()
    assert hook("input.value", "reach me at alice@example.com now") == (
        "reach me at [REDACTED_EMAIL] now"
    )


def test_redact_pii_is_idempotent():
    hook = redact_pii()
    once = hook("k", "card 4111 1111 1111 1111 and a@b.com")
    twice = hook("k", once)
    assert once == twice  # deterministic — the B4 content-hash precondition


def test_mask_never_truncates_non_pii_values():
    hook = redact_pii()
    long_value = "x" * 5000
    assert len(hook("output.value", long_value)) == 5000


def test_redact_keys_masks_by_exact_key():
    hook = redact_keys({"api_key"})
    assert hook("api_key", "sk-secret") == "[REDACTED]"
    assert hook("prompt", "keep me") == "keep me"


def test_mask_chain_composes():
    hook = mask_chain(redact_keys({"secret"}), redact_pii())
    assert hook("secret", "anything") == "[REDACTED]"
    assert hook("body", "a@b.com") == "[REDACTED_EMAIL]"


# --- export-path masking (both tiers) -------------------------------------


def test_mask_redacts_values_before_export(monkeypatch):
    sink = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k",
        endpoint="http://x",
        processor="simple",
        set_global=False,
        mask=redact_pii(),
    )
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span(
        "chat",
        attributes={OI_SPAN_KIND: "LLM", "input.value": "email bob@example.com"},
    ):
        pass
    provider.force_flush()

    (span,) = sink.get_finished_spans()
    assert span.attributes["input.value"] == "email [REDACTED_EMAIL]"


# --- hardening ------------------------------------------------------------


def test_rootless_http_span_is_dropped(monkeypatch):
    from opentelemetry.trace import SpanKind

    sink = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("t")
    # a bare HTTP client auto-span: parentless, CLIENT, no GenAI attributes
    with tracer.start_as_current_span("HTTP GET", kind=SpanKind.CLIENT):
        pass
    # a real root LLM span
    with tracer.start_as_current_span("chat", attributes={OI_SPAN_KIND: "LLM"}):
        pass
    provider.force_flush()

    names = {s.name for s in sink.get_finished_spans()}
    assert names == {"chat"}  # the rootless HTTP span was filtered out


def test_rootless_filter_can_be_disabled(monkeypatch):
    from opentelemetry.trace import SpanKind

    sink = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k",
        endpoint="http://x",
        processor="simple",
        set_global=False,
        filter_rootless_http=False,
    )
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("HTTP GET", kind=SpanKind.CLIENT):
        pass
    provider.force_flush()

    assert {s.name for s in sink.get_finished_spans()} == {"HTTP GET"}


def test_span_attribute_limit_is_raised(monkeypatch):
    sink = install_memory_exporter(monkeypatch)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("rich-llm") as span:
        for i in range(200):
            span.set_attribute(f"llm.msg.{i}", f"value-{i}")
    provider.force_flush()

    (exported,) = sink.get_finished_spans()
    # OTel's default cap is 128; ours is raised so all 200 survive.
    kept = [k for k in exported.attributes if k.startswith("llm.msg.")]
    assert len(kept) == 200
