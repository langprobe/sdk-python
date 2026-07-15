"""B1 — ``langprobe.init()`` + OTLP wiring + instrumentation registry.

These target the load-bearing behavior from the spec's acceptance criteria:
the exporter POSTs to ``<endpoint>/v1/traces`` for every endpoint-suffix
permutation, both auth headers ride along, a missing framework extra names
itself, and a second ``init()`` does not double-instrument.
"""

from __future__ import annotations

import pytest

import langprobe
from langprobe import otel
from langprobe import _instrumentations as instr


# --- pure helpers ---------------------------------------------------------


@pytest.mark.parametrize(
    "given",
    [
        "https://h.example.com",
        "https://h.example.com/",
        "https://h.example.com/v1/traces",
        "https://h.example.com/v1/traces/",
    ],
)
def test_traces_url_normalizes_every_suffix_permutation(given):
    assert otel._traces_url(given) == "https://h.example.com/v1/traces"


def test_auth_headers_sets_both_bearer_and_x_api_key():
    headers = otel._auth_headers("lt_pub.sec", None)
    assert headers["Authorization"] == "Bearer lt_pub.sec"
    assert headers["X-Api-Key"] == "lt_pub.sec"


def test_auth_headers_without_key_sets_no_auth():
    headers = otel._auth_headers(None, None)
    assert "Authorization" not in headers
    assert "X-Api-Key" not in headers


def test_auth_headers_merges_extra_headers():
    headers = otel._auth_headers("k", {"X-Trace-Env": "staging"})
    assert headers["X-Trace-Env"] == "staging"
    assert headers["Authorization"] == "Bearer k"


def test_resolve_endpoint_prefers_arg_then_env_then_default(monkeypatch):
    assert (
        otel._resolve_endpoint("https://arg.example.com") == "https://arg.example.com"
    )
    monkeypatch.setenv("LANGPROBE_ENDPOINT", "https://env.example.com")
    assert otel._resolve_endpoint(None) == "https://env.example.com"
    monkeypatch.delenv("LANGPROBE_ENDPOINT")
    assert otel._resolve_endpoint(None) == "http://localhost:7080"


def test_resolve_api_key_reads_both_env_names(monkeypatch):
    monkeypatch.setenv("LANGPROBE_INGEST_KEY", "from_ingest")
    assert otel._resolve_api_key(None) == "from_ingest"
    monkeypatch.setenv("LANGPROBE_API_KEY", "from_api")
    assert otel._resolve_api_key(None) == "from_api"
    assert otel._resolve_api_key("explicit") == "explicit"


# --- instrumentation registry --------------------------------------------


def test_unknown_instrumentation_name_lists_supported_names():
    with pytest.raises(ValueError) as exc:
        instr.resolve("not-a-framework")
    msg = str(exc.value)
    assert "not-a-framework" in msg
    assert "crewai" in msg  # names the supported set


def test_missing_extra_names_the_exact_pip_target():
    # openinference-instrumentation-crewai is not installed in the test venv,
    # so resolving it must raise a clear install hint, not a bare ImportError.
    with pytest.raises(langprobe.LangprobeError) as exc:
        instr.resolve("crewai")
    assert "langprobe[crewai]" in str(exc.value)


def test_instrumentation_name_accepts_hyphen_or_underscore():
    # both spellings resolve to the same registry entry (and same install hint)
    for name in ("pydantic-ai", "pydantic_ai"):
        with pytest.raises(langprobe.LangprobeError) as exc:
            instr.resolve(name)
        assert "langprobe[pydantic-ai]" in str(exc.value)


# --- init() wiring --------------------------------------------------------


def _fake_exporter():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    return InMemorySpanExporter()


def test_init_points_exporter_at_traces_url_with_both_headers(monkeypatch):
    captured = {}

    def fake_build(traces_url, headers, **_kw):
        captured["url"] = traces_url
        captured["headers"] = headers
        return _fake_exporter()

    monkeypatch.setattr(otel, "_build_exporter", fake_build)
    langprobe.init(
        api_key="lt_pub.sec",
        endpoint="https://h.example.com/",
        processor="simple",
        set_global=False,
    )
    assert captured["url"] == "https://h.example.com/v1/traces"
    assert captured["headers"]["Authorization"] == "Bearer lt_pub.sec"
    assert captured["headers"]["X-Api-Key"] == "lt_pub.sec"


def test_init_returns_a_working_provider_that_exports_spans(monkeypatch):
    exp = _fake_exporter()
    monkeypatch.setattr(otel, "_build_exporter", lambda *a, **k: exp)

    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("root"):
        pass
    provider.force_flush()

    spans = exp.get_finished_spans()
    assert [s.name for s in spans] == ["root"]


def test_init_second_call_does_not_reinstrument(monkeypatch):
    monkeypatch.setattr(otel, "_build_exporter", lambda *a, **k: _fake_exporter())
    calls = []

    class FakeInstrumentor:
        def instrument(self, **kw):
            calls.append(kw)

    monkeypatch.setattr(instr, "resolve", lambda name: FakeInstrumentor())

    langprobe.init(
        api_key="k",
        endpoint="http://x",
        instrumentations=["openai"],
        processor="simple",
        set_global=False,
    )
    langprobe.init(
        api_key="k",
        endpoint="http://x",
        instrumentations=["openai"],
        processor="simple",
        set_global=False,
    )
    assert len(calls) == 1  # second init() no-ops the re-instrumentation


def test_init_missing_otel_extra_raises_actionable_message(monkeypatch):
    def boom(*_a, **_k):
        raise ModuleNotFoundError("No module named 'opentelemetry'")

    # simulate the otel extra being absent at the point init() imports it
    monkeypatch.setattr(otel, "_build_exporter", boom)
    with pytest.raises(langprobe.LangprobeError) as exc:
        langprobe.init(api_key="k", endpoint="http://x", set_global=False)
    assert "langprobe[otel]" in str(exc.value)


def test_shutdown_is_idempotent():
    langprobe.shutdown()
    langprobe.shutdown()  # must not raise even when nothing was inited
