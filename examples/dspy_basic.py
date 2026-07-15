"""DSPy + langprobe — traced via OpenInference -> OTLP -> /v1/traces.

pip install "langprobe[otel,dspy]" dspy
export LANGPROBE_ENDPOINT=http://localhost:7080 LANGPROBE_API_KEY=lt_pub.sec
export OPENAI_API_KEY=sk-...
python examples/dspy_basic.py
"""

from __future__ import annotations

import langprobe

langprobe.init(
    instrumentations=["dspy"],
    service_name="dspy-example",
    processor="simple",
)

import dspy  # noqa: E402


def main() -> None:
    dspy.configure(lm=dspy.LM("openai/gpt-4o-mini"))
    qa = dspy.Predict("question -> answer")
    result = qa(question="What is the capital of France?")
    print(result.answer)


if __name__ == "__main__":
    main()
    langprobe.shutdown()
