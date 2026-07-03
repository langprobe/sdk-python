"""CrewAI + langprobe — traced via OpenInference -> OTLP -> /v1/traces.

pip install "langprobe[otel,crewai]" crewai
export LANGPROBE_ENDPOINT=http://localhost:7080 LANGPROBE_API_KEY=lt_pub.sec
export OPENAI_API_KEY=sk-...
python examples/crewai_basic.py
"""

from __future__ import annotations

import langprobe

langprobe.init(
    instrumentations=["crewai"],
    service_name="crewai-example",
    processor="simple",
)

from crewai import Agent, Crew, Task  # noqa: E402


def main() -> None:
    researcher = Agent(
        role="Researcher",
        goal="Give one crisp fact about the topic",
        backstory="A concise research assistant.",
        verbose=False,
    )
    task = Task(
        description="State one interesting fact about otters.",
        expected_output="A single sentence.",
        agent=researcher,
    )
    crew = Crew(agents=[researcher], tasks=[task], verbose=False)
    print(crew.kickoff())


if __name__ == "__main__":
    main()
    langprobe.shutdown()
