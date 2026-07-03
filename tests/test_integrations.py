"""Package consolidation — the langchain/langsmith shims as langprobe extras.

Both shims import their heavy deps (langchain/openai/anthropic) lazily, so the
consolidated import paths resolve with only langprobe's base install — which is
what CI exercises here.
"""

from __future__ import annotations


def test_langchain_handler_imports_from_consolidated_path():
    from langprobe.integrations.langchain import LangprobeCallbackHandler

    assert isinstance(LangprobeCallbackHandler, type)


def test_langsmith_shim_imports_from_consolidated_path():
    from langprobe.integrations.langsmith import (
        Client,
        traceable,
        wrap_anthropic,
        wrap_openai,
    )

    assert isinstance(Client, type)
    assert callable(traceable)
    assert callable(wrap_openai)
    assert callable(wrap_anthropic)


def test_integrations_are_not_imported_by_base_package():
    # Importing langprobe must not eagerly pull the integrations (keeps the
    # base install import-cheap). Checked in a fresh interpreter.
    import subprocess
    import sys

    code = (
        "import langprobe, sys; "
        "assert 'langprobe.integrations.langchain' not in sys.modules; "
        "assert 'langprobe.integrations.langsmith' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
