# Spec: OTel-Native SDK v2 + Agent-Native Onboarding

## Status / how to execute

This spec was generated from the approved design **"Learn from NeatLogs —
OTel-Native SDK + Agent-Native Onboarding"** (`langprobe/langprobe`, branch
`compare-neatlogs-plan`, status APPROVED). The **server side of that design
has already shipped** in the monorepo; this document specifies only the
**client side** — the pieces that land in `langprobe/sdk-python`.

It is written to be executed **item-by-item**, not all at once. Each
workstream below is independently shippable and carries its own goal,
exact module surface, public API, wedge-compatibility notes, test strategy,
and acceptance criteria. Ship them in the order they appear unless a
GATED/DEMAND-GATED marker says otherwise. Nothing here is code — it is the
contract the repo's maintainers/agents implement against.

This is the real debugger for agents. The SDK's only job is to get an
engineer's (or their coding agent's) traces flowing in the first ten
minutes, without ever truncating the LLM/tool I/O that the replay-diff
engine depends on. Every decision below serves that.

### What the server already does (the target — do NOT re-spec it)

Confirmed against the monorepo (`services/ingest-api/langprobe_ingest/`) so
this SDK targets real behavior, not an assumption:

- **`POST /v1/traces` accepts BOTH OTLP encodings.** Content-Type dispatch
  in `routers/otel.py`: `application/x-protobuf` (what the stock
  `opentelemetry-exporter-otlp-proto-http` sends) and `application/json`.
  A stock protobuf OTel exporter now ingests successfully — the 400 that
  used to greet a vanilla OpenInference setup is gone.
- **Span kinds.** The `RunKind` literal in `schemas.py` is now:
  `llm, chain, tool, agent, retriever, embedding, parser, workflow, task,
  guardrail, evaluator, reranker` (13 kinds; `reranker` split out of
  `retriever`). The SDK must emit and tolerate all of these.
- **End-user identity.** Read from the trace **ROOT span**'s attributes via
  the ordered fallback chain `enduser.id` → `user.id` → `session.user.id`
  (`attribute_mapping.json` key `end_user_id`), denormalized onto a new
  `end_user_id` column on the ClickHouse `run` row. `/threads` filters on it.
- **Attribute mapping is versioned data**, not code
  (`attribute_mapping.json`, top-level `version` field). Adding a source
  convention is a server-side data edit — the SDK does not carry a mapping.
- **Cost backfill.** Ingest computes `cost_usd` from tokens × model price
  when a span reports tokens only. The SDK does not need to price anything.
- **API-key auth.** Key form `lt_<public_id>.<secret>`. Accepted as
  `Authorization: Bearer <key>` **or** `X-Api-Key: <key>`
  (`auth.py` accepts either header; `X-Api-Key` takes precedence).

### Current SDK state (what exists today — the starting line)

The `langprobe` package is v0.0.1, `httpx`-only, with:

- `langprobe/langprobe/__init__.py` — exports `LangprobeClient`,
  `IngestClient`, `IngestRun/Span/Batch`, `trace`, `span`.
- `client.py` (`LangprobeClient`), `ingest.py` (`IngestClient`, native
  `POST /v1/runs` envelope), `control.py` (`ControlClient` read path),
  `trace.py` (`@trace` decorator + `span` context manager, contextvar
  tree via `_CURRENT_RUN`), `models.py` (dataclasses; `IngestRun` already
  has `session_id` + `user_id` fields), `_http.py` (`HTTP` transport, sets
  both `authorization: Bearer` and `x-api-key`), `_serialize.py`,
  `errors.py`.

There is **no** `init()`, **no** `identify()`, **no** OpenInference
loading, **no** OTLP exporter wiring, **no** `wrap_openai`/`wrap_anthropic`,
**no** mask hook, **no** `examples/`, **no** `tests/`, **no** CI.

Sibling packages `langprobe-langchain/` (callback handler) and
`langprobe-langsmith/` (compat shim) are separate distributions today.

### The two-tier integration story (read before B1 or B3)

Premise #4 of the design, stated honestly:

- **Breadth tier — OpenInference instrumentors.** `init()` loads OI
  instrumentors by name; they emit OTel spans that go straight out the
  OTLP exporter to `/v1/traces`. This is how langprobe covers ~20
  frameworks (CrewAI, DSPy, Pydantic AI, OpenAI Agents, LlamaIndex, …)
  without hand-writing adapters. **This traffic never touches langprobe's
  own wrappers.**
- **Depth tier — langprobe's owned wrappers.** `wrap_openai`,
  `wrap_anthropic`, the LangChain handler, and (B4) `wrap_litellm` stay
  the interception layer for core providers. They are where the Phase 2
  serve-from-capture mode flip lives, because langprobe controls that seam
  and OI instrumentors do not.

The load-bearing consequence, called out in B3: **the mask hook and any
capture/replay fidelity guarantee must hold for BOTH tiers.** A mask that
only wraps the depth tier leaves breadth-tier bytes (the majority of
traffic) unmasked. That is why B3's mask is a `SpanProcessor`, not a
wrapper feature.

### New dependency surface

B1/B3/B4 pull in the OTel SDK + exporter and OpenInference. These are
**optional extras** so the core `langprobe` install stays `httpx`-only for
callers who use `@trace`/`IngestClient` directly.

```toml
# langprobe/pyproject.toml  [project.optional-dependencies]
otel = [
  "opentelemetry-sdk>=1.27",
  "opentelemetry-exporter-otlp-proto-http>=1.27",
  "opentelemetry-api>=1.27",
]
# per-framework breadth extras (thin — each just pulls the OI instrumentor):
crewai      = ["openinference-instrumentation-crewai"]
dspy        = ["openinference-instrumentation-dspy"]
pydantic-ai = ["openinference-instrumentation-pydantic-ai"]
openai-agents = ["openinference-instrumentation-openai-agents"]
llama-index = ["openinference-instrumentation-llama-index"]
openai      = ["openinference-instrumentation-openai"]
anthropic   = ["openinference-instrumentation-anthropic"]
litellm     = ["openinference-instrumentation-litellm"]
# convenience aggregate:
all = ["langprobe[otel,crewai,dspy,pydantic-ai,openai-agents,llama-index]"]
```

`init()` must fail with a **clear, actionable** error (not an ImportError
traceback) when the `otel` extra is missing, e.g.
`langprobe.init(...) needs the OTel exporter: pip install "langprobe[otel]"`.
Likewise, naming an instrumentation whose extra isn't installed names the
exact extra to add.

---

## B1 — `langprobe.init()`: four lines to first trace

**Marker:** ship first. Additive minor version (see Versioning).

### Goal

Collapse "assemble an OTel tracer provider + OTLP exporter + OI
instrumentor + env vars" into one call:

```python
import langprobe
langprobe.init(
    api_key="lt_pub123.sec456",
    endpoint="https://your-langprobe.example.com",
    instrumentations=["crewai", "openai"],
    service_name="my-agent",
)
# ... your framework code runs unchanged; traces flow to /v1/traces
```

Four lines to a trace tree in `/runs`. This is the Stage-B success
criterion from the design (`≤ 4 lines of Python`).

### Exact new/changed modules

- **NEW `langprobe/langprobe/otel.py`** — the `init()` implementation and
  the OTel wiring. Keeps all OTel-SDK imports lazy/local so importing
  `langprobe` without the `otel` extra never fails.
- **CHANGED `langprobe/langprobe/__init__.py`** — export `init` and
  `shutdown`; add to `__all__`. Do **not** import `otel.py` at module top
  level (lazy import inside `init` to preserve the httpx-only base install).
- **NEW `langprobe/langprobe/_instrumentations.py`** — the name→instrumentor
  registry (breadth tier). A dict mapping short names to `(module_path,
  class_name, extra_name)` for the OI instrumentors, plus the resolver that
  imports and instantiates them and raises a clear "install
  `langprobe[<extra>]`" error on `ModuleNotFoundError`.

### Public API

```python
def init(
    *,
    api_key: str | None = None,         # falls back to LANGPROBE_API_KEY / LANGPROBE_INGEST_KEY
    endpoint: str | None = None,        # falls back to LANGPROBE_ENDPOINT / OTEL_EXPORTER_OTLP_ENDPOINT; default http://localhost:7080
    instrumentations: list[str] | None = None,   # OI breadth-tier names, e.g. ["crewai","openai"]
    service_name: str | None = None,    # OTel resource service.name; default "langprobe-app"
    headers: dict[str, str] | None = None,        # extra OTLP headers (merged with auth)
    resource_attributes: dict[str, str] | None = None,
    processor: str = "batch",           # "batch" (prod) | "simple" (tests/examples, sync export)
    mask: "MaskHook | None" = None,     # B3 — client-side mask SpanProcessor (see B3)
    set_global: bool = True,            # register as the global tracer provider
) -> "TracerProvider":
    ...

def shutdown(timeout_millis: int = 30_000) -> None:
    """Flush + shut down the provider init() created. Idempotent."""
```

Behavior:

1. Resolve `api_key`/`endpoint` from args → env (reuse the `env_first`
   helper pattern from `_http.py`; recognize both `LANGPROBE_*` and the
   standard `OTEL_EXPORTER_OTLP_ENDPOINT`).
2. Normalize the endpoint: the exporter must POST to `<endpoint>/v1/traces`.
   Accept an endpoint given with or without the `/v1/traces` suffix and
   with or without a trailing slash (reuse `normalize_host`). Do not
   double-append.
3. Build the OTLP HTTP **protobuf** exporter
   (`opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter`)
   pointed at the traces URL, with the auth header. **Send both**
   `Authorization: Bearer <key>` and `X-Api-Key: <key>` for parity with the
   native `_http.py` transport and the server's dual acceptance.
4. Build a `Resource` with `service.name` and any `resource_attributes`.
5. Build a `TracerProvider`; attach a `BatchSpanProcessor` (or
   `SimpleSpanProcessor` when `processor="simple"`). If `mask` is provided
   (B3), register the mask `SpanProcessor` **ahead of** the exporting
   processor so bytes are masked before export.
6. For each name in `instrumentations`, resolve via `_instrumentations.py`
   and call the OI instrumentor's `.instrument(tracer_provider=...)`.
7. If `set_global`, register as the global provider.
8. Return the provider (so advanced callers can add processors); stash it
   module-globally for `shutdown()`.

`init()` is **idempotent-safe**: a second call with the same endpoint
should not double-register instrumentors (guard with a module flag; log a
warning and no-op the re-instrumentation).

### Wedge-compatibility notes

- `init()` wires the **breadth tier only.** It does not replace `@trace` /
  `IngestClient` — those still speak the native `POST /v1/runs` envelope
  and remain the zero-dependency path. Both can coexist in one process
  (native runs + OTLP spans land in the same project via the same key).
- The **depth-tier** wrappers (`wrap_openai` etc., B4) are opt-in on top of
  `init()`; `init()` must leave a documented seam for them (they attach to
  the same provider). Do not fold the depth tier into `init()` — keep the
  two tiers legible.
- `endpoint` here is the **ingest** host (`/v1/traces`), NOT the
  control-plane host that `ControlClient` uses. Document this: `init()` is
  write-path only.

### Test strategy

- Unit: `init()` with a fake exporter (inject via `set_global=False` +
  provider return) asserts the traces URL is `<endpoint>/v1/traces` for
  all four endpoint-suffix permutations, and that both auth headers are set.
- Unit: naming an uninstalled instrumentation raises the clear
  `langprobe[<extra>]` error, not a bare `ModuleNotFoundError`.
- Unit: missing `otel` extra → clear install message.
- Unit: second `init()` no-ops re-instrumentation.
- Integration (with `processor="simple"` and a mock OTLP endpoint / VCR
  cassette): one instrumented call produces a span batch POSTed as
  `application/x-protobuf` to `/v1/traces`.

### Acceptance criteria

- Four lines (`import`, `init(...)`, framework call, done) land a correct
  trace tree in a live local langprobe `/runs`.
- Stock protobuf export to `/v1/traces` succeeds (no 400).
- Base `pip install langprobe` (no extras) still imports and runs `@trace`
  with zero OTel dependencies present.
- Errors name the exact extra to install.

---

## A4c — `identify()`: session + end-user propagation

**Marker:** ship alongside B1 (small, high-signal, unblocks the `/threads`
validation gate). This is the client half of A4; the server half shipped.

### Goal

Let an app declare *who the agent is serving* so it appears in `/threads`
and on the `run.end_user_id` column, without the caller hand-stamping OTel
attributes:

```python
import langprobe

with langprobe.identify(session_id="conv-42", end_user_id="user_789",
                        end_user_metadata={"plan": "pro"}):
    my_agent.run("...")   # every root span in this scope gets stamped
```

### Exact new/changed modules

- **NEW `langprobe/langprobe/identity.py`** — a `contextvars.ContextVar`
  holding the current identity, the `identify()` context manager, and a
  `current_identity()` accessor.
- **NEW: an OTel `SpanProcessor` — `_IdentityStampProcessor`** (co-located
  in `identity.py` or `otel.py`) registered by `init()`. On
  `on_start(span, parent_context)`, if the span is a **root span**
  (`span.parent is None`), it stamps the current identity onto the span's
  attributes using the OTel keys the server reads.
- **CHANGED `langprobe/langprobe/otel.py`** — `init()` always registers
  `_IdentityStampProcessor` (cheap; no-op when no identity is set).
- **CHANGED `langprobe/langprobe/__init__.py`** — export `identify`.
- **CHANGED `langprobe/langprobe/trace.py`** (native path parity) — when a
  `@trace` root run is created and an identity is active, populate the
  existing `IngestRun.session_id` and set `end_user_id` on the run. (Note:
  `models.py` `IngestRun` has `session_id` + `user_id` today but **no
  `end_user_id`** — add an `end_user_id: str | None = None` field and an
  `end_user_metadata: dict | None` field to `IngestRun` so the native path
  reaches feature parity with the OTLP path.)

### Public API

```python
@contextlib.contextmanager
def identify(
    *,
    session_id: str | None = None,
    end_user_id: str | None = None,
    end_user_metadata: dict[str, Any] | None = None,
) -> Iterator[None]:
    ...

def current_identity() -> "Identity | None": ...   # for advanced/manual use
```

### Attribute stamping (must match the server's readers exactly)

On the **root span only**:

- `end_user_id` → set attribute **`enduser.id`** (the first key in the
  server's `end_user_id` fallback chain `enduser.id` → `user.id` →
  `session.user.id`).
- `session_id` → set attribute **`session.id`** (the server's session key).
- `end_user_metadata` → flatten to `enduser.metadata.<k>` string attributes
  (deterministic order; skip non-scalar values or JSON-encode them). Keep
  this small — it rides the root span.

Rationale for root-span-only: the server sources end-user identity from the
trace root (`otel.py` reads `root.attributes`). Stamping every span would
be wasted bytes and could confuse child-span kind detection.

### Wedge-compatibility notes

- Propagation is **contextvar-based**, so it works across `async` and
  thread-pool boundaries the same way `@trace`'s `_CURRENT_RUN` does —
  reuse that pattern for consistency.
- `identify()` must be a no-op-safe context manager when `init()` was never
  called (breadth tier absent) — the native `@trace` path still picks up
  the identity via the `trace.py` change above.

### Test strategy

- Unit: inside `identify(...)`, `current_identity()` returns the values;
  outside/after, it's `None` (contextvar reset on exit, even on exception).
- Unit: `_IdentityStampProcessor.on_start` stamps `enduser.id` /
  `session.id` on a root span and stamps **nothing** on a child span
  (parent present).
- Unit (native path): a `@trace`-decorated root run inside `identify()`
  carries `session_id` + `end_user_id` in the emitted `IngestRun`.
- Integration: an example app that calls `identify()` produces a run whose
  `end_user_id` is filterable in `/threads` (the design's explicit A4
  acceptance criterion).

### Acceptance criteria

- An `end_user_id` set via `identify()` in an example app is filterable in
  `/threads`.
- Nested `identify()` scopes compose (inner overrides outer for set fields;
  unset fields inherit).

---

## A2 — `examples/` + CI

**Marker:** ship with/after B1 (examples exercise `init()`).

### Goal

One runnable, CI-tested example per breadth-tier framework, proving the
OI → OTLP → `/v1/traces` path lands a correct trace tree — and the repo's
first CI, since there is none today.

Frameworks (the design's five non-LangChain targets):
**CrewAI, DSPy, Pydantic AI, OpenAI Agents, LlamaIndex.**

### Exact new files

```
examples/
  README.md                     # how to run any example against a local langprobe
  crewai_basic.py               # each: langprobe.init(instrumentations=[...]) + minimal app
  dspy_basic.py
  pydantic_ai_basic.py
  openai_agents_basic.py
  llama_index_basic.py
tests/
  conftest.py                   # shared fixtures: mock/VCR OTLP endpoint, cassette dir
  cassettes/                    # VCR-style recorded LLM HTTP interactions (committed)
    crewai_basic.yaml
    dspy_basic.yaml
    ...
  test_examples_crewai.py       # one integration test per example
  test_examples_dspy.py
  test_examples_pydantic_ai.py
  test_examples_openai_agents.py
  test_examples_llama_index.py
  test_init.py                  # B1 unit tests
  test_identify.py              # A4c unit tests
  test_mask.py                  # B3 unit tests
.github/
  workflows/
    ci.yml
```

Each example: model the shape on NeatLogs' `examples/sdk_examples/`
one-file-per-framework layout, but the only langprobe-specific lines are
`import langprobe; langprobe.init(instrumentations=["<fw>"], processor="simple")`.
The rest is the framework's own hello-world. Keep them copy-pasteable.

### CI design (`.github/workflows/ci.yml`)

Mirror the monorepo's Python CI (ruff + pytest) **and its DCO gate** (per
project memory: the monorepo CI has a `dco` job that fails commits missing
a `Signed-off-by` trailer, plus a python job running `ruff check` / `ruff
format --check`).

- **Matrix:** Python **3.10, 3.11, 3.12, 3.13** (the design's stated
  matrix; note `langprobe`'s `requires-python` is `>=3.10`).
- **Jobs:**
  - `lint` — `ruff check .` and `ruff format --check .`.
  - `test` — `pip install -e "langprobe[all,dev]"` then `pytest`. **No live
    keys**: the LLM HTTP calls are served from committed VCR cassettes; the
    OTLP export target is a mock/in-process collector that captures the
    posted protobuf and asserts on span shape (kinds, tokens, model).
  - `dco` — verify every commit on the PR has a `Signed-off-by` trailer
    (match the monorepo's check; a `git log` grep job or the community
    `tim-actions/dco` action).
- **No network in `test`:** cassettes cover the LLM provider; the OTLP
  sink is local. CI must be green with zero secrets configured.

### VCR/cassette strategy

- Use `pytest` + `vcrpy` (or `pytest-recording`). Record once against a
  real provider locally with keys; commit the sanitized cassette
  (strip `Authorization` from recorded requests). CI replays.
- The OTLP export assertion does **not** go through the network: register a
  test `SpanExporter` (in-memory) on the provider `init()` returns
  (`set_global=False`, `processor="simple"`), run the example's body, then
  assert the captured spans have the right **kinds** (from the 13-kind set),
  **model**, **token counts**, and a sane tree (root + children). This is
  the design's "lands a correct trace tree" criterion, tested offline.

### Wedge-compatibility notes

- Examples must run with `processor="simple"` so spans flush synchronously
  before the process exits (batch processor + short-lived scripts drop
  spans). Document this in `examples/README.md` as the example-mode setting;
  production stays `batch`.

### Acceptance criteria

- ≥ 5 non-LangChain frameworks each have a runnable example + a CI
  integration test that asserts a correct trace tree (right span kinds,
  tokens, model) from committed cassettes.
- CI is green on 3.10–3.13 with **no secrets** configured.
- `ruff` + DCO gates pass, matching the monorepo's posture.

---

## B3 — Client-side `mask` hook + SDK hardening

**Marker:** ship after B1 (needs the provider `init()` builds). Self-hosted
posture makes this high-priority: bytes must be masked before they leave
the process.

### Goal

A client-side masking layer that runs **before** any span bytes are
exported, covering **both tiers** (breadth OI traffic + depth wrapper
traffic), plus the NeatLogs hardening items. Masking is a **`SpanProcessor`,
not a wrapper feature** — breadth-tier spans never touch langprobe's
wrappers, so a wrapper-level mask would miss the majority of traffic.

### Exact new/changed modules

- **NEW `langprobe/langprobe/mask.py`** — the `MaskHook` type + a
  `MaskingSpanProcessor(SpanProcessor)` that, on `on_end(span)` (or via a
  read-write span shim), applies the mask to attribute values before the
  span is handed to the exporting processor. Ship a couple of built-in
  masks (regex redactors for common PII: emails, obvious card/SSN patterns)
  and let callers pass a callable.
- **CHANGED `langprobe/langprobe/otel.py`** — `init(mask=...)` inserts
  `MaskingSpanProcessor` **before** the `BatchSpanProcessor` in the
  provider's processor chain; also applies the hardening settings below.

### Public API

```python
MaskHook = Callable[[str, Any], Any]     # (attribute_key, value) -> masked value

def init(..., mask: MaskHook | list[MaskHook] | None = None, ...): ...

# built-ins in langprobe.mask:
def redact_pii() -> MaskHook: ...              # emails, cards, SSNs
def redact_keys(keys: set[str]) -> MaskHook: ...  # exact attribute-key redaction
def mask_chain(*hooks: MaskHook) -> MaskHook: ...  # compose
```

Ordering: because OTel `SpanProcessor` chains run in registration order and
export happens in the exporting processor, `MaskingSpanProcessor` MUST be
registered ahead of the exporter. A read-only `ReadableSpan` can't be
mutated in `on_end`; the implementation must therefore either (a) use the
span's mutable attribute API during `on_end` before it becomes read-only,
or (b) wrap the exporter so masking happens on the export batch. **Choose
(b) — a `MaskingSpanExporter` that wraps the real OTLP exporter** — because
it is the only place guaranteed to see final bytes for both tiers and keeps
masking deterministic and export-adjacent. Document this decision inline;
it is load-bearing for the capture one-way door below.

### Hardening items (from the NeatLogs analysis)

1. **Streaming span closure / TTFT capture.** When an async LLM stream is
   abandoned (consumer stops iterating), the span must still be ended
   correctly rather than leaking open forever. Capture **time-to-first-token
   (TTFT)** as a span attribute on the first streamed chunk. This lives in
   the depth-tier wrappers (B4) for owned providers; for breadth-tier OI
   spans, document that TTFT depends on the upstream instrumentor and note
   which do/don't emit it. Add a finalizer/`weakref` safety net so an
   abandoned stream's span is force-ended on GC.
2. **Rootless-HTTP-span filtering.** Drop parentless HTTP-client auto-spans
   (e.g. a bare `requests`/`httpx` instrumentor span with no parent) that
   otherwise create junk one-span traces polluting `/runs`. Implement as a
   `SpanProcessor` filter (or an exporter-level drop) keyed on
   `span.parent is None and span kind is CLIENT and no GenAI/OI attributes`.
   Make it opt-outable (`init(filter_rootless_http=True)` default on).
3. **Raise OTel's 128-attribute span limit.** Rich LLM spans (many
   input/output messages, tool params) blow past OTel's default 128
   attributes/span and get silently dropped. `init()` must construct the
   provider with a raised `SpanLimits(max_attributes=...)` (e.g. 512 or
   configurable) so LLM attributes survive. Document the memory tradeoff.

### The capture one-way-door interaction (critical)

Per the design's constraint: `replay_capture` receives **POST-mask bytes**.
"Byte-exact" means *exact as exported* — never truncated, **not pre-mask**.
Therefore:

- The mask must be **deterministic** (same input → same output) and applied
  **identically** in B4's serve-from-capture mode, or content-hash matching
  breaks.
- The mask must **never truncate** LLM/tool I/O — masking replaces values,
  it does not drop or shorten them below what the diff engine needs. (The
  design's oversized-payload guards for *embedding vectors* live server-side
  in A1; the SDK mask must not introduce its own truncation.)
- Document this contract at the top of `mask.py` so no future change makes
  the mask non-deterministic or lossy.

### Test strategy

- Unit: a `MaskingSpanExporter` wrapping an in-memory exporter redacts
  emails/keys in exported span attributes; masking is idempotent
  (mask(mask(x)) == mask(x)) — a determinism guard for B4.
- Unit: rootless-HTTP filter drops a parentless CLIENT span with no GenAI
  attributes, keeps a root LLM span.
- Unit: provider built by `init()` has `SpanLimits.max_attributes` raised;
  a span with 200 attributes retains all 200.
- Unit: an abandoned async stream's span is force-ended (finalizer runs)
  and carries a TTFT attribute.
- Regression: masking does not shorten any attribute value string length
  vs. its unmasked-but-redacted-form (no truncation).

### Acceptance criteria

- No unmasked bytes leave the process for either tier when a mask is set
  (assert on the export sink, not the wrapper).
- Rich LLM spans (>128 attrs) are not silently truncated.
- Rootless junk HTTP spans do not appear in `/runs`.
- Mask is deterministic (idempotency test green) — the B4 precondition.

---

## B4 — Dual-mode wrap layer (observe | serve-from-capture) + `wrap_litellm`

**Marker:** **GATED on monorepo PR #15 (replay Phase 0 / replay diff
engine) landing.** Spec the mode-flip **seam** only now; do not build the
serve-from-capture body until the diff engine + `replay_capture` content-hash
format are merged and stable.

### Goal

The depth-tier wrappers become a **single path with two modes**:

- **observe** (default): wrap the provider client, record byte-exact I/O to
  `replay_capture`, pass the real call through.
- **serve-from-capture**: on a matching content-hash, return the recorded
  response *instead of* calling the provider — this is Phase 2 of the CEO
  plan's wedge, landing inside the SDK.

Plus a new **`wrap_litellm`** (CrewAI's underlying client and the dispatch
gateway's library) so the depth tier reaches the frameworks the breadth
tier observes.

### Exact new/changed modules (seam only, for now)

- **NEW `langprobe/langprobe/wrap.py`** — the shared dual-mode wrapper base:
  a `Mode = Literal["observe", "serve"]`, a `content_hash(request)` function
  (must match monorepo PR #15's key exactly — do NOT invent one; import/port
  the format), and the observe-path capture emit. `wrap_openai`,
  `wrap_anthropic`, `wrap_litellm` are thin adapters over this base.
- **NEW `langprobe/langprobe/wrappers/`** — `openai.py`, `anthropic.py`,
  `litellm.py` (the per-provider request/response normalization feeding
  `content_hash`).
- **Interaction with B3:** the wrappers emit **post-mask** bytes to
  `replay_capture` (see B3's one-way-door section). The mask runs in the
  export path; the wrappers must capture what would be exported, so the
  capture emit is downstream of the mask or uses the same deterministic
  mask function.

### The mode-flip seam (what to build now)

Define the seam so B3/B1 don't foreclose it:

```python
def wrap_openai(client, *, mode: Mode = "observe", capture=None): ...
def wrap_anthropic(client, *, mode: Mode = "observe", capture=None): ...
def wrap_litellm(*, mode: Mode = "observe", capture=None): ...   # module-level patch
```

- The wrapper computes `content_hash(request)` on every call **in both
  modes**.
- In `observe`, it calls through and records `(hash → response bytes)`.
- In `serve`, it looks the hash up in the supplied capture source and, on
  hit, short-circuits; on miss, it must **fail loud or fall through** per
  the diff engine's contract (decide when PR #15 lands — flag as the one
  open decision).
- The seam is a single branch on `mode`; everything else (hashing, capture
  format, mask) is shared. One path, two modes — the eng-review mandate.

### Wedge-compatibility notes

- This is the **only** tier where serve-from-capture can live — OI
  instrumentors observe but do not intercept the provider call, so they
  cannot serve. Keep the depth tier owned and thin.
- `content_hash` MUST be the same key the server's replay diff engine uses
  (PR #15). A divergent hash silently breaks matching — this is the single
  highest-risk coupling in the SDK. Add a cross-repo contract test.

### Test strategy (once ungated)

- Serve-from-capture smoke test on **one** provider (the Stage-B criterion):
  record in observe mode, flip to serve, assert the recorded response is
  returned without a network call and the hash matched.
- Capture-fidelity regression: byte-exact (post-mask, untruncated) I/O into
  `replay_capture` stays green through every SDK change — the one-way door.

### Acceptance criteria (once ungated)

- The wrap layer exposes the mode-flip seam with a passing
  serve-from-capture smoke test on one provider.
- Capture-fidelity regression test is green.
- `wrap_litellm` records CrewAI/LiteLLM calls in observe mode.

---

## B2 — SDK prompt client

**Marker:** **DEMAND-GATED.** Build only when a design partner asks to
consume prompts from code. Spec'd briefly here so it is ready, not so it is
built now — this is exactly the supply-without-demand trap the design's
closing section warns against.

### Goal

Fetch a prompt by name/label/version, compile `{{vars}}`,
stale-while-revalidate cache, offline fallback — closing the loop on the
existing prompt-management API (the `ControlClient._Prompts` read surface
already exists in `control.py`).

### Sketch (do not build until asked)

- **NEW `langprobe/langprobe/prompts.py`** — a `PromptClient` over the
  existing control-plane `/v1/prompts` endpoints (reuse `ControlClient`'s
  transport). `get(name, label="production", version=None)` →
  a `Prompt` with `.compile(**vars)` doing `{{var}}` substitution.
- Stale-while-revalidate on-disk cache keyed by `(name, label|version)`;
  serve cached on network failure (offline fallback).
- No new server work — this consumes what the control plane already serves.

### Acceptance criteria

- Deferred until a partner asks. When built: `get` + `.compile()` + SWR
  cache + offline fallback, with a cache-hit and an offline-fallback test.

---

## Package consolidation (Open Question #2)

**Marker:** decision, then optional follow-up.

### The question

Today there are three separate distributions: `langprobe`,
`langprobe-langsmith`, `langprobe-langchain`. The design's recommendation is
to **absorb** the shims as extras — the 3-package choice is itself a
papercut on the "first ten minutes" path.

### Proposed shape

- Move `langprobe-langchain/langprobe_langchain/` under the `langprobe`
  distribution as `langprobe.integrations.langchain` (or keep the import
  path via a namespace) and expose it via
  `pip install "langprobe[langchain]"` (extra pulls `langchain-core`).
- Same for the LangSmith shim → `pip install "langprobe[langsmith]"`.
- Keep the standalone distributions published for one deprecation cycle
  (they re-export from the consolidated package) so existing installs don't
  break; README's compatibility matrix updates to the extras form.
- This composes cleanly with the breadth extras already defined in B1 —
  `langprobe[langchain]`, `langprobe[crewai]`, etc. all live in one
  `optional-dependencies` table.

### Wedge-compatibility notes

- The LangChain handler is a **depth-tier** integration (it intercepts, and
  is a natural home for a future serve-from-capture path), so folding it in
  keeps the depth tier under one roof.
- Consolidation is **not** a prerequisite for B1/A4c/A2/B3 — sequence it
  whenever, but before the README rewrite so the docs describe one install
  story.

### Acceptance criteria

- `pip install "langprobe[langchain]"` yields the callback handler; the
  standalone package still works (re-export) for one cycle.
- README compatibility matrix shows extras, not three packages.

---

## Versioning & coordination

**B1 ships as an additive minor bump** (e.g. `0.0.1` → `0.1.0`): `init()`,
`identify()`, the `otel`/framework extras, `IngestRun.end_user_id` are all
**additive** — no breaking changes to `IngestClient`/`ControlClient`/
`@trace`/`span`. Bump `__version__` in `__init__.py` and `version` in
`langprobe/pyproject.toml`; keep `sdk_version` strings in `models.py` /
`ingest.py` (`"0.0.1"`, `"langprobe-py/0.0.1"`) in sync (there are hard-coded
`0.0.1` literals in `ingest.py` `submit_run_dict`, `models.py`
`IngestBatch.sdk_version`, and `_http.py`'s `user_agent` — update all).

**Coordination with the monorepo server:** every SDK behavior here targets
already-shipped server behavior (protobuf intake, 13 span kinds,
`enduser.id`/`session.id` readers, `end_user_id` column, cost backfill,
versioned mapping). No SDK release should assume server behavior that isn't
merged. The one forward-looking coupling is **B4's `content_hash`**, which
is GATED on PR #15 — do not ship B4 until that format is merged and a
cross-repo contract test pins it. Publish B1/A4c/A2/B3 first; they are
independent of PR #15/#17.

### Suggested ship order

1. **B1** (`init()` + extras) — the headline DX win.
2. **A4c** (`identify()`) — small, unblocks the `/threads` validation gate.
3. **A2** (`examples/` + CI) — proves B1/A4c on five frameworks; first CI.
4. **B3** (mask + hardening) — self-hosted posture; B4 precondition.
5. **Package consolidation** — one install story before the README rewrite.
6. **B4** — GATED on PR #15.
7. **B2** — DEMAND-GATED.

Each is an independent PR against `main`.
