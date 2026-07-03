# langprobe examples

One runnable example per breadth-tier framework. Each is the framework's own
hello-world plus **two langprobe lines**:

```python
import langprobe
langprobe.init(instrumentations=["<framework>"], processor="simple")
```

The OpenInference instrumentor named in `init()` emits OTel spans that flow
straight out the OTLP exporter to your langprobe `/v1/traces`; open `/runs` to
see the trace tree.

## Run one against a local langprobe

```bash
# 1. install langprobe + the framework's extra + the framework itself
pip install "langprobe[otel,crewai]" crewai

# 2. point at your langprobe ingest host + give it your key
export LANGPROBE_ENDPOINT="http://localhost:7080"
export LANGPROBE_API_KEY="lt_pub123.sec456"
export OPENAI_API_KEY="sk-..."          # the example's own LLM provider

# 3. run
python examples/crewai_basic.py
```

Swap `crewai` for `dspy`, `pydantic-ai`, `openai-agents`, or `llama-index`.

## Why `processor="simple"`

These are short-lived scripts. `processor="simple"` exports each span
synchronously so nothing is lost when the process exits. Production code should
use the default `processor="batch"`.

## CI / recorded cassettes

The offline test that ships today (`tests/test_trace_tree_shape.py`) exercises
the `init()` → OTLP → span-shape path with a synthetic OpenInference trace and
an in-memory exporter — no network, no keys. Per-framework integration tests
that replay recorded LLM traffic are the remaining follow-up: record a cassette
once against a real provider (strip `Authorization`), commit it under
`tests/cassettes/`, then assert the captured spans with
`tests/otlp_harness.assert_valid_trace_tree`.
