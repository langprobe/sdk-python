# langprobe — Python SDKs

Open-source Python SDKs for [langprobe](https://github.com/langprobe/langprobe), the self-hosted LLM observability + eval-rigor + agent-replay platform.

## What's in here

| Package | Install | What it is |
|---|---|---|
| **`langprobe`** | `pip install langprobe` | Native SDK. The canonical surface — `IngestClient` + `ControlClient`, `@trace` decorator, `with span()` context manager. Use this for new code. |
| **`langprobe-langsmith`** | `pip install langprobe-langsmith` | Drop-in compat shim for the `langsmith` package. One-line import migration: `from langsmith import Client, traceable` → `from langprobe_langsmith import Client, traceable`. Same call shapes, same decorators. |
| **`langprobe-langchain`** | `pip install langprobe-langchain` | LangChain / LangGraph callback bridge. `LangprobeCallbackHandler` you pass to `Runnable.invoke(..., config={"callbacks": [...]})`. Tree-aware, thread-safe. |

All three are independent: install only what you need.

## Quick start (native)

```bash
pip install langprobe
```

```python
from langprobe import LangprobeClient, trace

client = LangprobeClient(
    endpoint="https://your-langprobe.example.com",
    api_key="tb_...",
)

@trace
def my_agent(prompt: str) -> str:
    # your agent logic
    return llm_call(prompt)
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
| New code | `langprobe` |
| Existing LangSmith code | `langprobe-langsmith` (one-line import change) |
| LangChain / LangGraph apps | `langprobe-langchain` (drop in a callback handler) |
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
