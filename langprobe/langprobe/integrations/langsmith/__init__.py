"""LangSmith-compat shim — consolidated under ``langprobe``.

    pip install "langprobe[langsmith]"
    from langprobe.integrations.langsmith import Client, traceable

Point the shim at a langprobe ingest host and codebases calling the LangSmith
``Client`` / ``traceable`` surface keep working — runs land in langprobe
without an SDK rewrite. See the module docstrings for the parity contract.
"""

from .client import Client
from .traceable import traceable
from .wrappers import wrap_anthropic, wrap_openai

__all__ = ["Client", "traceable", "wrap_anthropic", "wrap_openai"]
