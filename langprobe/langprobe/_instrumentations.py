"""Breadth-tier instrumentation registry.

``init(instrumentations=[...])`` names OpenInference instrumentors by short
name; this module maps each name to the module/class that provides it and to
the pip **extra** that installs it. The registry is *data* — adding a
framework is a one-line edit here plus an extra in ``pyproject.toml``.

The instrumentors themselves are optional dependencies. Importing this module
never imports any of them; resolution is lazy and, on a missing dependency,
raises a clear "install ``langprobe[<extra>]``" error rather than leaking a
bare ``ModuleNotFoundError``.
"""

from __future__ import annotations

import importlib
from typing import Any

from .errors import LangprobeError

# short name -> (module_path, class_name, pip_extra)
INSTRUMENTORS: dict[str, tuple[str, str, str]] = {
    "openai": ("openinference.instrumentation.openai", "OpenAIInstrumentor", "openai"),
    "anthropic": (
        "openinference.instrumentation.anthropic",
        "AnthropicInstrumentor",
        "anthropic",
    ),
    "crewai": ("openinference.instrumentation.crewai", "CrewAIInstrumentor", "crewai"),
    "dspy": ("openinference.instrumentation.dspy", "DSPyInstrumentor", "dspy"),
    "pydantic-ai": (
        "openinference.instrumentation.pydantic_ai",
        "OpenInferencePydanticAIInstrumentor",
        "pydantic-ai",
    ),
    "openai-agents": (
        "openinference.instrumentation.openai_agents",
        "OpenAIAgentsInstrumentor",
        "openai-agents",
    ),
    "llama-index": (
        "openinference.instrumentation.llama_index",
        "LlamaIndexInstrumentor",
        "llama-index",
    ),
    "litellm": (
        "openinference.instrumentation.litellm",
        "LiteLLMInstrumentor",
        "litellm",
    ),
}


def _canonical(name: str) -> str:
    """Accept hyphen or underscore spellings; the registry keys use hyphens."""
    return name.strip().lower().replace("_", "-")


def supported_names() -> list[str]:
    return sorted(INSTRUMENTORS)


def resolve(name: str) -> Any:
    """Import and instantiate the instrumentor for ``name``.

    Raises ``ValueError`` for an unknown short name, or ``LangprobeError`` with
    an actionable install hint when the framework's extra is not installed.
    """
    key = _canonical(name)
    entry = INSTRUMENTORS.get(key)
    if entry is None:
        raise ValueError(
            f"Unknown instrumentation {name!r}. "
            f"Supported: {', '.join(supported_names())}."
        )
    module_path, class_name, extra = entry
    try:
        module = importlib.import_module(module_path)
    except ModuleNotFoundError as exc:
        raise LangprobeError(
            f"Instrumentation {name!r} needs its extra: "
            f'pip install "langprobe[{extra}]"'
        ) from exc
    instrumentor_cls = getattr(module, class_name)
    return instrumentor_cls()
