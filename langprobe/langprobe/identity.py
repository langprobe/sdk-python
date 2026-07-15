"""``identify()`` — declare who the agent is serving.

Propagates a session + end-user identity through a ``contextvars.ContextVar``
(the same mechanism ``@trace`` uses), so it flows across ``async`` and
thread-pool boundaries. The identity is stamped onto the **root span** of a
trace via the OTel keys the server reads (``enduser.id`` / ``session.id``) —
that stamping lives in ``otel.py`` (it needs the OTel SDK); this module stays
pure stdlib so ``trace.py`` can import it without pulling in opentelemetry.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass
from typing import Any, Iterator

import contextvars

# OTel attribute keys the server sources end-user identity from (root span).
ATTR_END_USER_ID = "enduser.id"
ATTR_SESSION_ID = "session.id"
ATTR_METADATA_PREFIX = "enduser.metadata."


@dataclass(frozen=True)
class Identity:
    session_id: str | None = None
    end_user_id: str | None = None
    end_user_metadata: dict[str, Any] | None = None


_CURRENT_IDENTITY: contextvars.ContextVar[Identity | None] = contextvars.ContextVar(
    "langprobe_identity", default=None
)


def current_identity() -> Identity | None:
    """The identity active in the current context, or ``None``."""
    return _CURRENT_IDENTITY.get()


@contextlib.contextmanager
def identify(
    *,
    session_id: str | None = None,
    end_user_id: str | None = None,
    end_user_metadata: dict[str, Any] | None = None,
) -> Iterator[None]:
    """Declare the session/end-user for every root span in this scope.

    Nested scopes compose: a set field overrides the enclosing scope, an unset
    field inherits it, and metadata dicts merge. Safe to use with or without
    ``init()`` — the native ``@trace`` path picks the identity up regardless.
    """
    merged = _merge(_CURRENT_IDENTITY.get(), session_id, end_user_id, end_user_metadata)
    token = _CURRENT_IDENTITY.set(merged)
    try:
        yield
    finally:
        _CURRENT_IDENTITY.reset(token)


def _merge(
    parent: Identity | None,
    session_id: str | None,
    end_user_id: str | None,
    end_user_metadata: dict[str, Any] | None,
) -> Identity:
    if parent is None:
        return Identity(session_id, end_user_id, end_user_metadata)
    metadata = parent.end_user_metadata
    if end_user_metadata is not None:
        metadata = {**(parent.end_user_metadata or {}), **end_user_metadata}
    return Identity(
        session_id=session_id if session_id is not None else parent.session_id,
        end_user_id=end_user_id if end_user_id is not None else parent.end_user_id,
        end_user_metadata=metadata,
    )


def flatten_metadata(metadata: dict[str, Any] | None) -> list[tuple[str, Any]]:
    """``{k: v}`` -> ``(enduser.metadata.k, v)`` pairs, deterministic order.

    Scalars (str/bool/int/float) ride as-is; anything else is JSON-encoded so
    the value stays a valid OTel attribute. Keep this small — it rides the
    root span.
    """
    if not metadata:
        return []
    out: list[tuple[str, Any]] = []
    for key in sorted(metadata):
        value = metadata[key]
        if not isinstance(value, (str, bool, int, float)):
            value = json.dumps(value, default=str, sort_keys=True)
        out.append((f"{ATTR_METADATA_PREFIX}{key}", value))
    return out
