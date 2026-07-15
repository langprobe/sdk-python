"""DEPRECATED — use ``langprobe.integrations.langchain``.

The LangChain / LangGraph callback bridge now lives in the ``langprobe``
distribution:

    pip install "langprobe[langchain]"
    from langprobe.integrations.langchain import LangprobeCallbackHandler

This standalone package re-exports it for one deprecation cycle so existing
installs keep working.
"""

import warnings

from langprobe.integrations.langchain import LangprobeCallbackHandler

warnings.warn(
    "langprobe_langchain is deprecated; import from "
    'langprobe.integrations.langchain instead (pip install "langprobe[langchain]").',
    DeprecationWarning,
    stacklevel=2,
)

__all__ = ["LangprobeCallbackHandler"]
__version__ = "0.1.0"
