# langprobe — Python SDKs

Open-source Python SDKs for [langprobe](https://github.com/langprobe/langprobe), the self-hosted LLM observability + eval-rigor + agent-replay platform.

## What's in here

One package, `langprobe`, with everything as optional **extras** — install only
what you need:

| Install | What you get |
|---|---|
| `pip install langprobe` | Native SDK. `IngestClient` + `ControlClient`, `@trace` decorator, `with span()` context manager, `identify()`. httpx-only. |
| `pip install "langprobe[otel]"` | `langprobe.init(...)` — OTel tracer provider + OTLP/protobuf exporter to `/v1/traces` in four lines. |
| `pip install "langprobe[crewai]"` (or `dspy`, `pydantic-ai`, `openai-agents`, `llama-index`, `openai`, `anthropic`, `litellm`) | The matching OpenInference instrumentor for `init(instrumentations=[...])`. |
| `pip install "langprobe[langchain]"` | LangChain / LangGraph callback bridge — `from langprobe.integrations.langchain import LangprobeCallbackHandler`. |
| `pip install "langprobe[langsmith]"` | LangSmith-compat shim — `from langprobe.integrations.langsmith import Client, traceable`. |

The standalone `langprobe-langsmith` / `langprobe-langchain` distributions are
**deprecated**; they re-export from `langprobe.integrations.*` for one cycle.

## Quick start (native)

```bash
pip install langprobe
```

```python
from langprobe import LangprobeClient, trace

client = LangprobeClient(
    endpoint="https://your-langprobe.example.com",
    api_key="lt_...",
)

@trace
def my_agent(prompt: str) -> str:
    # your agent logic
    return llm_call(prompt)
```

## Quick start (frameworks, four lines)

```bash
pip install "langprobe[otel,crewai]"
```

```python
import langprobe

langprobe.init(
    api_key="lt_pub123.sec456",
    endpoint="https://your-langprobe.example.com",
    instrumentations=["crewai"],
)
# your framework code runs unchanged; traces flow to /v1/traces
```

## OpenTelemetry / non-Python

Java, Go, Rust, .NET, Ruby, etc. should send traces via OpenTelemetry directly:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=https://your-langprobe.example.com/v1/traces
```

The langprobe ingest accepts OTLP HTTP/JSON and translates OpenInference + OTel GenAI semantic conventions to native runs/spans automatically. No SDK required in those languages.

## Compatibility matrix

| Source | What to install |
|---|---|
| New code | `langprobe` (`@trace`) or `langprobe[otel]` (`init()`) |
| CrewAI / DSPy / Pydantic AI / OpenAI Agents / LlamaIndex | `langprobe[otel,<framework>]` + `init(instrumentations=["<framework>"])` |
| Existing LangSmith code | `langprobe[langsmith]` (one-line import change) |
| LangChain / LangGraph apps | `langprobe[langchain]` (drop in a callback handler) |
| Other Python frameworks | `langprobe` + manual instrumentation |

## License

Apache-2.0. See [LICENSE](./LICENSE).

## Contributing

PRs welcome. Each package has its own `pyproject.toml`; develop locally with:

```bash
cd langprobe           # or langprobe-langsmith / langprobe-langchain
pip install -e ".[dev]"
pytest
```
