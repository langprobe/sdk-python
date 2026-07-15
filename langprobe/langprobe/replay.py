"""Depth-tier replay: byte-exact capture + dual-mode (observe | serve) seam.

The depth-tier wrappers (``wrap_openai`` / ``wrap_anthropic`` / ``wrap_litellm``)
are the one place langprobe *intercepts* the provider call, so they are the only
place a Phase-2 serve-from-capture flip can live — OpenInference instrumentors
observe but do not intercept.

**content_hash parity — the highest-risk coupling in the SDK.** ``content_hash``
is a VERBATIM port of the monorepo ingest-worker
(``langprobe_worker.writer._content_hash`` / ``_replay_payload_parts``, schema
0003 ``replay_capture``): a NUL-joined sha256 over the payload that determines
replay determinism (``model + temperature + inputs + outputs`` for an LLM call;
``inputs + outputs`` for tool/retrieval). A capture the SDK records is therefore
byte-identical to the server's content-address. Pinned by golden tests against
the server's own formula — do not "improve" the formula here.

**Serve correlation is Phase-2 roadmap server-side.** The monorepo's replay
diff engine (PR #15) is Phase 0 (span-id pairing); the request→capture match
key for client serve-from-capture is not defined server-side yet. So the serve
lookup uses ``request_key`` — the SDK-local *request projection* of the same
fields, minus outputs (which don't exist before the call). It is deliberately
separate from ``content_hash`` and documented as SDK-local; when the server
ships Phase-2 correlation this is the seam that adopts it.

Pure stdlib (no opentelemetry) so importing it never pulls the ``otel`` extra.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable, Literal

from .errors import LangprobeError

Mode = Literal["observe", "serve"]

# span.kind -> replay_capture.kind. Ported from writer._REPLAY_KIND_BY_SPAN_KIND:
# only IO at the boundary matters for deterministic replay; orchestration kinds
# (chain/agent/embedding/parser/workflow/task/guardrail/evaluator) are excluded.
_REPLAY_KIND_BY_SPAN_KIND: dict[str, str] = {
    "llm": "llm_call",
    "tool": "tool_io",
    "retriever": "retrieval",
    "reranker": "retrieval",
}


class ReplayMiss(LangprobeError):
    """Serve mode found no capture for a request. Raised loudly — never a
    silent fall-through to the provider (matches the diff engine's stance
    that a missing capture is surfaced, not swallowed)."""


def _replay_payload_parts(
    replay_kind: str,
    model: str | None,
    temperature: float | None,
    inputs: str | None,
    outputs: str | None,
) -> list[str]:
    """The byte payload that determines replay determinism per kind.
    Verbatim port of ``writer._replay_payload_parts``."""
    if replay_kind == "llm_call":
        temp_str = "" if temperature is None else f"{float(temperature):.6f}"
        return [model or "", temp_str, inputs or "", outputs or ""]
    return [inputs or "", outputs or ""]


def _sha256_parts(parts: list[str]) -> str:
    """NUL-joined sha256 hex. Verbatim port of ``writer._content_hash``
    (the NUL separator can't collide with the JSON payloads)."""
    blob = "\x00".join(parts).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def content_hash(
    *,
    span_kind: str,
    inputs: str | None,
    outputs: str | None,
    model: str | None = None,
    temperature: float | None = None,
) -> str:
    """The server-parity content-address for a replay-relevant span.

    Raises ``ValueError`` for a span kind the server does not capture
    (chain/agent/embedding/parser/...).
    """
    replay_kind = _REPLAY_KIND_BY_SPAN_KIND.get(span_kind)
    if replay_kind is None:
        raise ValueError(
            f"span kind {span_kind!r} is not replay-relevant "
            f"(capturable kinds: {sorted(_REPLAY_KIND_BY_SPAN_KIND)})"
        )
    return _sha256_parts(
        _replay_payload_parts(replay_kind, model, temperature, inputs, outputs)
    )


def request_key(
    *,
    span_kind: str,
    inputs: str | None,
    model: str | None = None,
    temperature: float | None = None,
) -> str:
    """SDK-local serve-lookup key: the request projection (no outputs), so it
    is stable before the response exists. See the module docstring."""
    replay_kind = _REPLAY_KIND_BY_SPAN_KIND.get(span_kind, "tool_io")
    if replay_kind == "llm_call":
        temp_str = "" if temperature is None else f"{float(temperature):.6f}"
        parts = [model or "", temp_str, inputs or ""]
    else:
        parts = [inputs or ""]
    return _sha256_parts(parts)


@dataclass
class Capture:
    request_key: str
    content_hash: str
    response: Any
    model: str | None = None


class CaptureStore:
    """In-memory request_key -> Capture map. The default capture source; swap in
    a persistent implementation with the same ``get``/``put`` shape."""

    def __init__(self) -> None:
        self._by_request: dict[str, Capture] = {}

    def get(self, request_key: str) -> Capture | None:
        return self._by_request.get(request_key)

    def put(self, capture: Capture) -> None:
        self._by_request[capture.request_key] = capture

    def __len__(self) -> int:
        return len(self._by_request)


def observe_or_serve(
    *,
    mode: Mode,
    request: dict[str, Any],
    call_through: Callable[[], Any],
    serialize_response: Callable[[Any], str],
    capture: CaptureStore,
) -> Any:
    """One path, two modes — the eng-review mandate.

    ``request`` is the normalized request dict: ``span_kind``, ``model``,
    ``temperature``, ``inputs`` (already serialized to the string the span
    carries). In **observe** the provider is called and the response recorded
    keyed by ``request_key`` with the server-parity ``content_hash``; in
    **serve** a matching capture short-circuits the call, and a miss raises
    ``ReplayMiss`` (loud, never silent).
    """
    key = request_key(
        span_kind=request["span_kind"],
        model=request.get("model"),
        temperature=request.get("temperature"),
        inputs=request.get("inputs"),
    )

    if mode == "serve":
        hit = capture.get(key)
        if hit is None:
            raise ReplayMiss(
                f"no capture for request_key {key[:12]}… "
                f"(model={request.get('model')!r}); serve mode will not "
                f"silently call the provider"
            )
        return hit.response

    response = call_through()
    outputs = serialize_response(response)
    digest = content_hash(
        span_kind=request["span_kind"],
        model=request.get("model"),
        temperature=request.get("temperature"),
        inputs=request.get("inputs"),
        outputs=outputs,
    )
    capture.put(
        Capture(
            request_key=key,
            content_hash=digest,
            response=response,
            model=request.get("model"),
        )
    )
    return response
