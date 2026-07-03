"""Client-side masking hooks + the rootless-HTTP-span predicate.

**One-way-door contract (load-bearing — read before changing anything here).**
The replay engine receives POST-mask bytes; "byte-exact" means *exact as
exported*, never truncated. Therefore a mask hook MUST be:

- **deterministic** — same input always yields the same output. B4's
  serve-from-capture applies the identical mask, so any randomness or
  environment-dependence silently breaks content-hash matching; and
- **non-truncating** — it *replaces* values, it never drops or shortens
  LLM/tool I/O below what the diff engine needs.

Both properties are covered by tests; keep them green. This module is pure
stdlib (no opentelemetry) so importing it never pulls in the ``otel`` extra —
the ``SpanExporter`` wrappers that apply these hooks live lazily in ``otel.py``.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable

# (attribute_key, value) -> masked value
MaskHook = Callable[[str, Any], Any]

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CREDIT_CARD = re.compile(r"\b(?:\d[ -]?){13,16}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


def redact_pii() -> MaskHook:
    """Redact emails, credit-card-like runs, and US SSNs in string values.

    Replacement tokens contain no digits or ``@`` so re-applying the hook is a
    no-op (idempotent → deterministic). Non-string values pass through.
    """

    def _hook(key: str, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        value = _EMAIL.sub("[REDACTED_EMAIL]", value)
        value = _CREDIT_CARD.sub("[REDACTED_CC]", value)
        value = _SSN.sub("[REDACTED_SSN]", value)
        return value

    return _hook


def redact_keys(keys: Iterable[str]) -> MaskHook:
    """Redact the value of any attribute whose key is in ``keys``."""
    keyset = set(keys)

    def _hook(key: str, value: Any) -> Any:
        return "[REDACTED]" if key in keyset else value

    return _hook


def mask_chain(*hooks: MaskHook) -> MaskHook:
    """Compose hooks left-to-right into a single hook."""

    def _hook(key: str, value: Any) -> Any:
        for hook in hooks:
            value = hook(key, value)
        return value

    return _hook


def normalize_mask(mask: MaskHook | list[MaskHook] | None) -> MaskHook | None:
    """Coerce ``None`` / a single hook / a list of hooks into one hook."""
    if mask is None:
        return None
    if isinstance(mask, (list, tuple)):
        return mask_chain(*mask)
    return mask


# --- rootless-HTTP-span filtering -----------------------------------------

_GENAI_PREFIXES = ("gen_ai.", "llm.", "openinference.")


def _has_genai_attrs(attributes: Any) -> bool:
    if not attributes:
        return False
    return any(str(k).startswith(_GENAI_PREFIXES) for k in attributes)


def is_rootless_http_span(span: Any) -> bool:
    """A parentless CLIENT span with no GenAI/OI attributes — junk to drop.

    These are bare ``requests``/``httpx`` auto-spans that otherwise create
    one-span traces polluting ``/runs``.
    """
    if span.parent is not None:
        return False
    kind_name = getattr(getattr(span, "kind", None), "name", "")
    if kind_name != "CLIENT":
        return False
    return not _has_genai_attrs(span.attributes)
