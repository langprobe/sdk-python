"""A4c — ``identify()`` session + end-user propagation.

Covers both tiers: the contextvar/scope semantics, the OTel root-span stamp
(``enduser.id`` / ``session.id`` — the exact keys the server reads), and the
native ``@trace`` path picking the identity up onto the emitted ``IngestRun``.
"""

from __future__ import annotations

import pytest

import langprobe
from langprobe import otel
from langprobe.identity import current_identity, identify


# --- contextvar / scope semantics ----------------------------------------


def test_current_identity_is_set_inside_and_clear_outside():
    assert current_identity() is None
    with identify(session_id="s", end_user_id="u"):
        ident = current_identity()
        assert ident.session_id == "s"
        assert ident.end_user_id == "u"
    assert current_identity() is None


def test_identity_is_reset_even_on_exception():
    with pytest.raises(ValueError):
        with identify(session_id="s"):
            raise ValueError("boom")
    assert current_identity() is None


def test_nested_scopes_compose_inner_overrides_unset_inherits():
    with identify(session_id="outer", end_user_id="u1"):
        with identify(session_id="inner"):
            ident = current_identity()
            assert ident.session_id == "inner"  # inner overrides
            assert ident.end_user_id == "u1"  # unset field inherits outer
        # back to outer scope
        assert current_identity().session_id == "outer"


def test_nested_metadata_merges():
    with identify(end_user_metadata={"plan": "pro", "region": "us"}):
        with identify(end_user_metadata={"plan": "enterprise"}):
            md = current_identity().end_user_metadata
            assert md == {"plan": "enterprise", "region": "us"}


# --- OTel root-span stamp -------------------------------------------------


def _in_memory_exporter():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    return InMemorySpanExporter()


def test_stamps_root_span_only_with_server_keys(monkeypatch):
    exp = _in_memory_exporter()
    monkeypatch.setattr(otel, "_build_exporter", lambda *a, **k: exp)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("t")

    with identify(
        session_id="conv-42", end_user_id="user_789", end_user_metadata={"plan": "pro"}
    ):
        with tracer.start_as_current_span("root"):
            with tracer.start_as_current_span("child"):
                pass
    provider.force_flush()

    spans = {s.name: s for s in exp.get_finished_spans()}
    assert spans["root"].attributes["enduser.id"] == "user_789"
    assert spans["root"].attributes["session.id"] == "conv-42"
    assert spans["root"].attributes["enduser.metadata.plan"] == "pro"
    # child (parent present) is not stamped
    assert "enduser.id" not in spans["child"].attributes
    assert "session.id" not in spans["child"].attributes


def test_no_identity_leaves_root_span_unstamped(monkeypatch):
    exp = _in_memory_exporter()
    monkeypatch.setattr(otel, "_build_exporter", lambda *a, **k: exp)
    provider = langprobe.init(
        api_key="k", endpoint="http://x", processor="simple", set_global=False
    )
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("root"):
        pass
    provider.force_flush()
    (root,) = exp.get_finished_spans()
    assert "enduser.id" not in root.attributes


# --- native @trace path ---------------------------------------------------


class _CapturingIngest:
    def __init__(self):
        self.runs = []

    def submit_run(self, run, spans=None):
        self.runs.append(run)
        return {}


def test_native_trace_run_picks_up_identity():
    fake = _CapturingIngest()

    @langprobe.trace(client=fake)
    def work():
        return "ok"

    with identify(
        session_id="conv-1", end_user_id="user-9", end_user_metadata={"plan": "pro"}
    ):
        work()

    run = fake.runs[0]
    assert run.session_id == "conv-1"
    assert run.end_user_id == "user-9"
    assert run.end_user_metadata == {"plan": "pro"}


def test_native_trace_without_identity_leaves_fields_none():
    fake = _CapturingIngest()

    @langprobe.trace(client=fake)
    def work():
        return "ok"

    work()
    run = fake.runs[0]
    assert run.session_id is None
    assert run.end_user_id is None
