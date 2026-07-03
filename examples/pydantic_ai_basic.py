"""Pydantic AI + langprobe — traced via OpenInference -> OTLP -> /v1/traces.

pip install "langprobe[otel,pydantic-ai]" pydantic-ai
export LANGPROBE_ENDPOINT=http://localhost:7080 LANGPROBE_API_KEY=lt_pub.sec
export OPENAI_API_KEY=sk-...
python examples/pydantic_ai_basic.py
"""

from __future__ import annotations

import langprobe

langprobe.init(
    instrumentations=["pydantic-ai"],
    service_name="pydantic-ai-example",
    processor="simple",
)

from pydantic_ai import Agent  # noqa: E402


def main() -> None:
    agent = Agent("openai:gpt-4o-mini", system_prompt="Be concise.")
    result = agent.run_sync("Name one interesting fact about otters.")
    print(result.output)


if __name__ == "__main__":
    main()
    langprobe.shutdown()
