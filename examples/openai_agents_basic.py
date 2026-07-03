"""OpenAI Agents SDK + langprobe — traced via OpenInference -> OTLP -> /v1/traces.

pip install "langprobe[otel,openai-agents]" openai-agents
export LANGPROBE_ENDPOINT=http://localhost:7080 LANGPROBE_API_KEY=lt_pub.sec
export OPENAI_API_KEY=sk-...
python examples/openai_agents_basic.py
"""

from __future__ import annotations

import langprobe

langprobe.init(
    instrumentations=["openai-agents"],
    service_name="openai-agents-example",
    processor="simple",
)

from agents import Agent, Runner  # noqa: E402


def main() -> None:
    agent = Agent(name="Assistant", instructions="Be concise.")
    result = Runner.run_sync(agent, "Name one interesting fact about otters.")
    print(result.final_output)


if __name__ == "__main__":
    main()
    langprobe.shutdown()
