"""Native Python SDK for langprobe.

Langprobe-shaped client (not LangSmith-mimicking). Two surfaces:

  - **Ingest** (write path): post traces to ingest-api's
    ``POST /v1/runs`` native envelope.
  - **Control** (read path): query the control-plane API for runs,
    traces, threads, datasets, prompts, eval-runs, comparisons,
    poll-runs, playground sessions.

For LangSmith-compat callers, use ``langprobe-langsmith-shim`` —
that package matches the LangSmith ``Client`` / ``traceable`` shape
verbatim. This package is the langprobe-native surface.
"""

from typing import TYPE_CHECKING, Any

from .client import LangprobeClient
from .errors import LangprobeError, LangprobeHTTPError
from .identity import identify
from .ingest import IngestClient
from .models import IngestSpan, IngestRun, IngestBatch
from .prompts import Prompt, PromptClient
from .trace import trace, span
from .wrap import wrap_anthropic, wrap_litellm, wrap_openai

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .otel import init, shutdown

__all__ = [
    "LangprobeClient",
    "LangprobeError",
    "LangprobeHTTPError",
    "IngestClient",
    "IngestRun",
    "IngestSpan",
    "IngestBatch",
    "Prompt",
    "PromptClient",
    "trace",
    "span",
    "identify",
    "wrap_openai",
    "wrap_anthropic",
    "wrap_litellm",
    "init",
    "shutdown",
]
__version__ = "0.1.0"


def __getattr__(name: str) -> Any:
    # Lazy: importing ``langprobe`` stays httpx-only. The OTel wiring in
    # ``otel.py`` is only loaded when ``init``/``shutdown`` are first accessed.
    if name in ("init", "shutdown"):
        from . import otel

        return getattr(otel, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
