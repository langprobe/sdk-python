"""B4 — depth-tier replay: content-hash parity + dual-mode capture seam.

`content_hash` is a VERBATIM port of the monorepo ingest-worker
(`writer._content_hash` / `_replay_payload_parts`, schema 0003 replay_capture).
The golden digests below were produced by running the server's own formula, so
these tests fail loudly if the SDK's content-address ever drifts from the
server's — the single highest-risk coupling in the SDK.
"""

from __future__ import annotations

import pytest

import langprobe
from langprobe.replay import (
    CaptureStore,
    ReplayMiss,
    content_hash,
    observe_or_serve,
    request_key,
)


# --- content_hash parity (golden, pinned to the server's formula) ----------


def test_llm_content_hash_matches_server_formula():
    # server golden: sha256("gpt-4o\x000.000000\x00<inputs>\x00<outputs>")
    digest = content_hash(
        span_kind="llm",
        model="gpt-4o",
        temperature=0.0,
        inputs='{"messages":[{"role":"user","content":"hi"}]}',
        outputs='{"content":"hello"}',
    )
    assert digest == "b2362585d80ba5097e97331e8bb5227ab8682450101fbaf6fd16bbf9913877eb"


def test_tool_content_hash_matches_server_formula():
    digest = content_hash(
        span_kind="tool",
        inputs='{"q":"weather"}',
        outputs='{"temp":"72F"}',
    )
    assert digest == "f32d12faa3fcc5cedd67c94264849ca28eca7b806905518a61ef8b5c98b87ba9"


def test_llm_content_hash_temperature_none_matches_server():
    digest = content_hash(
        span_kind="llm", model="claude-3", temperature=None, inputs="in", outputs="out"
    )
    assert digest == "1909864710124ebb43eabcf4247a962611a7889b9b3ccf3f9322db5769133011"


def test_reranker_hashes_like_retrieval():
    # writer maps reranker -> retrieval (inputs+outputs), same as retriever
    as_reranker = content_hash(span_kind="reranker", inputs="q", outputs="docs")
    as_retriever = content_hash(span_kind="retriever", inputs="q", outputs="docs")
    assert as_reranker == as_retriever


def test_non_replayable_span_kind_is_rejected():
    # embedding/parser/chain/agent are orchestration — not replay-relevant
    for kind in ("chain", "agent", "embedding", "parser"):
        with pytest.raises(ValueError):
            content_hash(span_kind=kind, inputs="a", outputs="b")


# --- serve-lookup request key (SDK-local, request projection) --------------


def test_request_key_ignores_outputs():
    # the serve key is computed from the request only (no outputs), so it is
    # stable before the response exists
    k1 = request_key(span_kind="llm", model="gpt-4o", temperature=0.0, inputs="ask")
    k2 = request_key(span_kind="llm", model="gpt-4o", temperature=0.0, inputs="ask")
    assert k1 == k2


def test_request_key_varies_with_request_fields():
    base = request_key(span_kind="llm", model="gpt-4o", temperature=0.0, inputs="ask")
    assert base != request_key(
        span_kind="llm", model="gpt-4o", temperature=0.7, inputs="ask"
    )
    assert base != request_key(
        span_kind="llm", model="gpt-4o-mini", temperature=0.0, inputs="ask"
    )
    assert base != request_key(
        span_kind="llm", model="gpt-4o", temperature=0.0, inputs="other"
    )


# --- dual-mode seam --------------------------------------------------------


def _norm(inputs, outputs=""):
    return {
        "span_kind": "llm",
        "model": "gpt-4o",
        "temperature": 0.0,
        "inputs": inputs,
    }


def test_observe_calls_through_and_records():
    store = CaptureStore()
    calls = []

    def call_through():
        calls.append(1)
        return "REAL-RESPONSE"

    result = observe_or_serve(
        mode="observe",
        request=_norm("ask"),
        call_through=call_through,
        serialize_response=lambda r: f'{{"content":"{r}"}}',
        capture=store,
    )
    assert result == "REAL-RESPONSE"
    assert calls == [1]  # provider was actually called
    cap = store.get(request_key(**_norm("ask")))
    assert cap is not None
    assert cap.response == "REAL-RESPONSE"
    # capture carries the server-parity content-address (inputs+outputs)
    assert cap.content_hash == content_hash(
        span_kind="llm",
        model="gpt-4o",
        temperature=0.0,
        inputs="ask",
        outputs='{"content":"REAL-RESPONSE"}',
    )


def test_serve_returns_capture_without_calling_through():
    store = CaptureStore()
    # record in observe mode first
    observe_or_serve(
        mode="observe",
        request=_norm("ask"),
        call_through=lambda: "RECORDED",
        serialize_response=lambda r: r,
        capture=store,
    )

    def must_not_call():
        raise AssertionError("serve mode must not call the provider on a hit")

    result = observe_or_serve(
        mode="serve",
        request=_norm("ask"),
        call_through=must_not_call,
        serialize_response=lambda r: r,
        capture=store,
    )
    assert result == "RECORDED"


def test_serve_miss_fails_loud():
    store = CaptureStore()
    with pytest.raises(ReplayMiss):
        observe_or_serve(
            mode="serve",
            request=_norm("never-recorded"),
            call_through=lambda: "x",
            serialize_response=lambda r: r,
            capture=store,
        )


def test_replay_symbols_exported_lazily():
    # wrap_* are exported from the top-level package
    assert callable(langprobe.wrap_openai)
    assert callable(langprobe.wrap_anthropic)
    assert callable(langprobe.wrap_litellm)
