"""First-party integrations, consolidated under the ``langprobe`` distribution.

Each integration is an optional extra so the base install stays httpx-only:

    pip install "langprobe[langchain]"   # langprobe.integrations.langchain
    pip install "langprobe[langsmith]"   # langprobe.integrations.langsmith

The former standalone ``langprobe-langchain`` / ``langprobe-langsmith``
distributions now re-export from here for one deprecation cycle.
"""
