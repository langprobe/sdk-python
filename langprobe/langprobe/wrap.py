"""Depth-tier wrappers — ``wrap_openai`` / ``wrap_anthropic`` / ``wrap_litellm``.

Thin adapters over the dual-mode seam in ``replay.py``. Each normalizes a
provider's request/response into the ``(span_kind, model, temperature, inputs,
outputs)`` shape the seam hashes, then runs ``observe_or_serve``:

- **observe** (default): call the provider, record byte-exact I/O keyed by the
  serve-lookup key with the server-parity ``content_hash``, return the response.
- **serve**: return the recorded response on a match; raise ``ReplayMiss`` on a
  miss (loud, never a silent provider call).

We do not subclass the vendor clients (their internals shift between minor
versions) — we return an attribute-forwarding proxy that replaces only the one
call path. Vendor libraries are never imported at module load, so importing
``langprobe`` stays dependency-light and httpx-only.
"""

from __future__ import annotations

import functools
import json
from typing import Any, Callable

from .errors import LangprobeError
from .replay import CaptureStore, Mode, observe_or_serve


def _serialize(value: Any) -> str:
    try:
        return json.dumps(value, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


class _AttrProxy:
    """Delegates attribute access to ``_target`` except for ``_overrides``."""

    def __init__(self, target: Any, overrides: dict[str, Any]) -> None:
        object.__setattr__(self, "_target", target)
        object.__setattr__(self, "_overrides", overrides)

    def __getattr__(self, name: str) -> Any:
        overrides = object.__getattribute__(self, "_overrides")
        if name in overrides:
            return overrides[name]
        return getattr(object.__getattribute__(self, "_target"), name)


def _traced_call(
    real_call: Callable[..., Any],
    normalize_request: Callable[[dict[str, Any]], dict[str, Any]],
    serialize_response: Callable[[Any], str],
    mode: Mode,
    capture: CaptureStore,
) -> Callable[..., Any]:
    @functools.wraps(real_call)
    def _call(*args: Any, **kwargs: Any) -> Any:
        request = normalize_request(kwargs)
        return observe_or_serve(
            mode=mode,
            request=request,
            call_through=lambda: real_call(*args, **kwargs),
            serialize_response=serialize_response,
            capture=capture,
        )

    return _call


# --- request/response normalizers -----------------------------------------


def _chat_request(kwargs: dict[str, Any]) -> dict[str, Any]:
    """OpenAI / LiteLLM chat-completions request → normalized shape."""
    inputs = {
        "messages": kwargs.get("messages"),
        "max_tokens": kwargs.get("max_tokens"),
        "tools": kwargs.get("tools"),
    }
    return {
        "span_kind": "llm",
        "model": kwargs.get("model"),
        "temperature": kwargs.get("temperature"),
        "inputs": _serialize({k: v for k, v in inputs.items() if v is not None}),
    }


def _anthropic_request(kwargs: dict[str, Any]) -> dict[str, Any]:
    inputs = {
        "messages": kwargs.get("messages"),
        "system": kwargs.get("system"),
        "max_tokens": kwargs.get("max_tokens"),
        "tools": kwargs.get("tools"),
    }
    return {
        "span_kind": "llm",
        "model": kwargs.get("model"),
        "temperature": kwargs.get("temperature"),
        "inputs": _serialize({k: v for k, v in inputs.items() if v is not None}),
    }


def _openai_response_text(resp: Any) -> str:
    try:
        return resp.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        return _serialize(resp)


def _anthropic_response_text(resp: Any) -> str:
    try:
        return resp.content[0].text
    except (AttributeError, IndexError, TypeError):
        return _serialize(resp)


# --- public wrappers ------------------------------------------------------


def wrap_openai(
    client: Any, *, mode: Mode = "observe", capture: CaptureStore | None = None
) -> Any:
    """Wrap an OpenAI client; intercepts ``chat.completions.create``."""
    capture = CaptureStore() if capture is None else capture
    traced = _traced_call(
        client.chat.completions.create,
        _chat_request,
        _openai_response_text,
        mode,
        capture,
    )
    completions = _AttrProxy(client.chat.completions, {"create": traced})
    chat = _AttrProxy(client.chat, {"completions": completions})
    return _AttrProxy(client, {"chat": chat})


def wrap_anthropic(
    client: Any, *, mode: Mode = "observe", capture: CaptureStore | None = None
) -> Any:
    """Wrap an Anthropic client; intercepts ``messages.create``."""
    capture = CaptureStore() if capture is None else capture
    traced = _traced_call(
        client.messages.create,
        _anthropic_request,
        _anthropic_response_text,
        mode,
        capture,
    )
    messages = _AttrProxy(client.messages, {"create": traced})
    return _AttrProxy(client, {"messages": messages})


def wrap_litellm(
    *,
    mode: Mode = "observe",
    capture: CaptureStore | None = None,
    _module: Any = None,
    _import: Callable[[], Any] | None = None,
) -> CaptureStore:
    """Patch ``litellm.completion`` in place (module-level). Returns the capture
    store so callers can inspect / persist it. ``_module`` / ``_import`` are test
    seams."""
    capture = CaptureStore() if capture is None else capture
    litellm = _module
    if litellm is None:
        try:
            litellm = _import() if _import is not None else __import__("litellm")
        except ModuleNotFoundError as exc:
            raise LangprobeError(
                'wrap_litellm needs litellm: pip install "langprobe[litellm]"'
            ) from exc
    litellm.completion = _traced_call(
        litellm.completion, _chat_request, _openai_response_text, mode, capture
    )
    return capture
