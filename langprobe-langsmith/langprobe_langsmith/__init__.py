"""DEPRECATED — use ``langprobe.integrations.langsmith``.

The LangSmith-compat shim now lives in the ``langprobe`` distribution:

    pip install "langprobe[langsmith]"
    from langprobe.integrations.langsmith import Client, traceable

This standalone package re-exports it for one deprecation cycle so existing
installs keep working. Migration::

    # before
    from langprobe_langsmith import Client, traceable
    # after
    from langprobe.integrations.langsmith import Client, traceable
"""

import warnings

from langprobe.integrations.langsmith import (
    Client,
    traceable,
    wrap_anthropic,
    wrap_openai,
)

warnings.warn(
    "langprobe_langsmith is deprecated; import from "
    'langprobe.integrations.langsmith instead (pip install "langprobe[langsmith]").',
    DeprecationWarning,
    stacklevel=2,
)

__all__ = ["Client", "traceable", "wrap_anthropic", "wrap_openai"]
__version__ = "0.1.0"
