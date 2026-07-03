"""LlamaIndex + langprobe — traced via OpenInference -> OTLP -> /v1/traces.

pip install "langprobe[otel,llama-index]" llama-index
export LANGPROBE_ENDPOINT=http://localhost:7080 LANGPROBE_API_KEY=lt_pub.sec
export OPENAI_API_KEY=sk-...
python examples/llama_index_basic.py
"""

from __future__ import annotations

import langprobe

langprobe.init(
    instrumentations=["llama-index"],
    service_name="llama-index-example",
    processor="simple",
)

from llama_index.core.llms import ChatMessage  # noqa: E402
from llama_index.llms.openai import OpenAI  # noqa: E402


def main() -> None:
    llm = OpenAI(model="gpt-4o-mini")
    response = llm.chat([ChatMessage(role="user", content="One fact about otters?")])
    print(response.message.content)


if __name__ == "__main__":
    main()
    langprobe.shutdown()
