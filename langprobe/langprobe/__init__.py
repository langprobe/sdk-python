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

from .client import LangprobeClient
from .errors import LangprobeError, LangprobeHTTPError
from .ingest import IngestClient
from .models import IngestSpan, IngestRun, IngestBatch
from .trace import trace, span

__all__ = [
    "LangprobeClient",
    "LangprobeError",
    "LangprobeHTTPError",
    "IngestClient",
    "IngestRun",
    "IngestSpan",
    "IngestBatch",
    "trace",
    "span",
]
__version__ = "0.0.1"
