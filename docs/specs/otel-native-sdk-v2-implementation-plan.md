# Implementation Plan: OTel-Native SDK v2

Companion to [`otel-native-sdk-v2.md`](./otel-native-sdk-v2.md). The spec is
the contract; this is the execution order, the file-level task breakdown, and
the gates. Grounded against the current code on `main` (verified 2026-07-02).

## Status (as built)

Delivered on branch `feat/b1-init-otel` — **all seven workstreams are
implemented** (74 tests, `ruff` clean; CI matrix green on 3.10–3.13).

- **B1 / A4c / A2 / B3 / consolidation** — done (see below).
- **B4** — done. Monorepo PR #15 (Phase 0 replay) has merged, so the gate is
  lifted. `content_hash` is a **verbatim port** of the ingest-worker's
  `writer._content_hash` / `_replay_payload_parts`, pinned by golden tests
  against digests the server's own formula produced — no invention.
  serve-from-capture correlation is still Phase-2 *roadmap* server-side, so the
  serve lookup uses a documented SDK-local `request_key`; the seam adopts the
  server key when Phase 2 ships.
- **B2** — done. `PromptClient` resolves name→version over existing endpoints,
  compiles `{{vars}}`, SWR cache + offline fallback. (Was demand-gated; built
  as part of the full-parity pass.)
- **Envelope parity** — added `inputs_obj_ref` / `outputs_obj_ref` to
  `IngestRun`/`IngestSpan` to match the server's `RunIngest`/`SpanIngest`.

### Known remaining gaps (server capabilities, not in the v2 spec)

- **Attachment upload** (`POST` multipart to ingest-api) — the SDK can now
  *reference* object-store payloads via `*_obj_ref`, but does not yet upload
  them. A multipart client is a separate follow-up.
- **A2 cassettes** — offline harness + synthetic-trace test ship; the five
  per-framework cassette tests need recording against live provider keys.
- **Server-only surfaces** (agent-view API, MCP server, replay run endpoints
  from PR #17) are consumed by agents/MCP clients, not the Python SDK — no SDK
  parity work required.

## Ground truth (verified against the repo)

- `langprobe/pyproject.toml` — v0.0.1, single dep `httpx>=0.25`, `dev` extra
  (`pytest`, `ruff`). No `optional-dependencies` for otel/frameworks yet.
- `langprobe/langprobe/__init__.py` — exports `LangprobeClient`,
  `IngestClient`, `IngestRun/Span/Batch`, `trace`, `span`; `__version__ = "0.0.1"`.
- `models.py` — `IngestRun` has `session_id` + `user_id`, **no `end_user_id`**,
  no `end_user_metadata`. `IngestBatch.sdk_version = "0.0.1"` (`models.py:84`).
- `_http.py` — `env_first()`, `normalize_host()` (rstrip `/`), `HTTP` sets both
  `authorization: Bearer` and `x-api-key` (`_http.py:65-66`); `user_agent =
  "langprobe-py/0.0.1"` (`_http.py:46`).
- `ingest.py` — native `POST /v1/runs`; hard-coded `"0.0.1"` in
  `submit_run_dict` (`ingest.py:91`).
- `trace.py` — `@trace` + `span`, contextvar `_CURRENT_RUN`. Root run built in
  `sync_wrapper`/`async_wrapper`; does **not** read any identity.
- `control.py` — `_Prompts` surface already exists (`/v1/prompts` read path) →
  B2 has a server surface to consume.
- No `tests/`, no `examples/`, no `.github/`. Sibling dists
  `langprobe-langchain/` (416-line `handler.py`) and `langprobe-langsmith/`.

The spec is accurate. No re-spec needed — proceed to build.

## Execution order (each row is one independent PR against `main`)

| # | PR | Workstream | Gate | Ship |
|---|----|-----------|------|------|
| 1 | `feat: langprobe.init() + otel extras` | B1 | none | now |
| 2 | `feat: identify() session + end-user` | A4c | none | now (with/after #1) |
| 3 | `test: examples + first CI` | A2 | needs #1/#2 | now |
| 4 | `feat: mask hook + hardening` | B3 | needs #1 | now |
| 5 | `refactor: consolidate langchain/langsmith as extras` | Consolidation | independent | before README rewrite |
| 6 | `feat: dual-mode wrap layer + wrap_litellm` | B4 | **GATED: monorepo PR #15** | blocked |
| 7 | `feat: SDK prompt client` | B2 | **DEMAND-GATED** | deferred |

PRs 1–4 are the shippable core and are independent of PR #15/#17. Do 1 first
(everything else attaches to the provider it builds), then 2/4 can go in
parallel, then 3 ties them together with tests.

The version bump (0.0.1 → 0.1.0) rides **PR #1** — it introduces the first
new public API. See Versioning at the bottom.

---

## PR #1 — B1: `langprobe.init()` + optional extras

**Goal:** four lines → first trace tree in `/runs` via OI → OTLP → `/v1/traces`.

### Files
- **NEW `langprobe/langprobe/otel.py`** — `init()` + `shutdown()`. All
  `opentelemetry.*` imports **lazy/local inside functions** so `import
  langprobe` stays httpx-only.
- **NEW `langprobe/langprobe/_instrumentations.py`** — `dict` mapping short
  name → `(module_path, class_name, extra_name)` for OI instrumentors + a
  resolver that raises a clear `pip install "langprobe[<extra>]"` message on
  `ModuleNotFoundError`.
- **CHANGED `__init__.py`** — add `init`, `shutdown` to imports/`__all__`.
  **Lazy** — do not import `otel.py` at top level; wrap in a function that
  imports on call, or `__getattr__`-style deferral, to preserve httpx-only base.
- **CHANGED `pyproject.toml`** — add the `optional-dependencies` table from the
  spec (`otel`, per-framework breadth extras, `all` aggregate).

### Key implementation decisions
1. Resolve `api_key`/`endpoint` via `env_first` (reuse `_http.py`): keys
   `LANGPROBE_API_KEY`/`LANGPROBE_INGEST_KEY`; endpoint
   `LANGPROBE_ENDPOINT`/`OTEL_EXPORTER_OTLP_ENDPOINT`; default
   `http://localhost:7080`.
2. Endpoint normalization: exporter must POST to `<endpoint>/v1/traces`.
   Accept the 4 permutations (± `/v1/traces`, ± trailing `/`) via
   `normalize_host` + suffix check; never double-append.
3. Build **protobuf** exporter
   (`opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter`)
   with **both** `Authorization: Bearer` and `X-Api-Key` headers.
4. `Resource(service.name=..., **resource_attributes)`; `TracerProvider`;
   `BatchSpanProcessor` (or `SimpleSpanProcessor` when `processor="simple"`).
   Leave the `mask` param wired to insert B3's processor ahead of the exporter
   (accept the kwarg now; no-op until #4 lands).
5. For each `instrumentations` name → resolve → `.instrument(tracer_provider=)`.
6. `set_global` registers global provider; stash module-global for `shutdown()`.
7. **Idempotent-safe:** module flag guards double-instrumentation (log warn,
   no-op re-instrument on a second `init()` with same endpoint).

### Tests (`tests/test_init.py`)
- Traces URL is `<endpoint>/v1/traces` for all 4 suffix permutations.
- Both auth headers set on the exporter.
- Uninstalled instrumentation → clear `langprobe[<extra>]` error, not bare
  `ModuleNotFoundError`.
- Missing `otel` extra → clear install message.
- Second `init()` no-ops re-instrumentation.
- Integration: `processor="simple"` + in-memory exporter → one instrumented
  call yields a span batch (assert shape; protobuf/`/v1/traces` covered in A2).

### Acceptance
Four lines land a correct tree in a live local `/runs`; stock protobuf export
(no 400); base `pip install langprobe` still imports + runs `@trace` with zero
OTel deps; errors name the exact extra.

---

## PR #2 — A4c: `identify()` session + end-user propagation

**Goal:** declare who the agent serves → `/threads` + `run.end_user_id`, no
hand-stamped OTel attrs. Both tiers (OTLP + native `@trace`).

### Files
- **NEW `langprobe/langprobe/identity.py`** — `Identity` dataclass, a
  `contextvars.ContextVar`, the `identify()` context manager,
  `current_identity()`, and `_IdentityStampProcessor(SpanProcessor)`.
- **CHANGED `otel.py`** — `init()` **always** registers
  `_IdentityStampProcessor` (cheap; no-op when no identity set).
- **CHANGED `models.py`** — add `end_user_id: str | None = None` and
  `end_user_metadata: dict | None = None` to `IngestRun`.
- **CHANGED `trace.py`** — when building a root run, if `current_identity()`
  is set, populate `session_id` + `end_user_id` (+ metadata) on the `IngestRun`.
  Applies in **both** `sync_wrapper` and `async_wrapper`.
- **CHANGED `__init__.py`** — export `identify`.

### Attribute stamping — root span only (`span.parent is None`)
Match the server's readers **exactly**:
- `end_user_id` → attribute **`enduser.id`** (first in server fallback chain).
- `session_id` → attribute **`session.id`**.
- `end_user_metadata` → flatten to `enduser.metadata.<k>` scalar attrs
  (deterministic order; JSON-encode / skip non-scalars). Keep small.

### Tests (`tests/test_identify.py`)
- Contextvar in/out (reset on exit incl. exception).
- `_IdentityStampProcessor.on_start` stamps root span, stamps nothing on child.
- Native path: `@trace` root inside `identify()` carries `session_id` +
  `end_user_id` in the emitted `IngestRun`.
- Nested scopes compose (inner overrides set fields; unset inherit).
- No-op-safe when `init()` never called.

### Acceptance
`end_user_id` set via `identify()` is filterable in `/threads`; nested scopes
compose.

---

## PR #3 — A2: `examples/` + first CI

**Goal:** one runnable, CI-tested example per breadth framework proving OI →
OTLP → correct tree, offline. Repo's first CI.

Frameworks: **CrewAI, DSPy, Pydantic AI, OpenAI Agents, LlamaIndex.**

### Files
```
examples/README.md, crewai_basic.py, dspy_basic.py, pydantic_ai_basic.py,
         openai_agents_basic.py, llama_index_basic.py
tests/conftest.py, cassettes/*.yaml, test_examples_<fw>.py (×5),
      test_init.py, test_identify.py, test_mask.py
.github/workflows/ci.yml
```
Each example: only langprobe-specific lines are
`import langprobe; langprobe.init(instrumentations=["<fw>"], processor="simple")`
— rest is the framework's hello-world. Copy-pasteable.

### CI (`.github/workflows/ci.yml`) — mirror the monorepo
- **Matrix:** Python 3.10 / 3.11 / 3.12 / 3.13.
- `lint`: `ruff check .` + `ruff format --check .`.
- `test`: `pip install -e "langprobe[all,dev]"` then `pytest`. **No secrets** —
  LLM calls served from committed VCR cassettes (strip `Authorization`); OTLP
  target is an **in-memory `SpanExporter`** on the provider `init()` returns
  (`set_global=False`, `processor="simple"`), asserting span **kinds** (13-kind
  set), **model**, **tokens**, tree shape.
- `dco`: every PR commit has a `Signed-off-by` trailer (match monorepo; git-log
  grep or `tim-actions/dco`).

### Acceptance
≥5 non-LangChain frameworks each: runnable example + CI integration test
asserting correct tree; CI green on 3.10–3.13 with **no secrets**; ruff + DCO
pass.

---

## PR #4 — B3: mask hook + hardening

**Goal:** mask **before bytes leave the process**, both tiers. Mask is a
`SpanProcessor`/exporter wrapper, **not** a wrapper feature (breadth spans
never touch our wrappers).

### Files
- **NEW `langprobe/langprobe/mask.py`** — `MaskHook = Callable[[str, Any], Any]`;
  built-ins `redact_pii()`, `redact_keys(keys)`, `mask_chain(*hooks)`; the
  **`MaskingSpanExporter`** wrapping the real OTLP exporter.
- **CHANGED `otel.py`** — `init(mask=..., filter_rootless_http=True,
  max_attributes=512)` wires masking exporter + hardening.

### Decisions (load-bearing)
- **Wrap the exporter, not `on_end`** (option (b) in spec): `ReadableSpan` is
  read-only in `on_end`; the export-batch wrap is the only place guaranteed to
  see final bytes for both tiers and keeps masking deterministic. Document
  inline.
- **Hardening:**
  1. Streaming span closure + TTFT: force-end abandoned streams via
     finalizer/`weakref`; TTFT attr on first chunk (depth-tier owned providers;
     document breadth-tier dependence on upstream instrumentor).
  2. Rootless-HTTP filter: drop `parent is None` + CLIENT kind + no GenAI/OI
     attrs. Opt-outable (`filter_rootless_http=True` default).
  3. Raise `SpanLimits(max_attributes=512)` (configurable) so rich LLM spans
     survive OTel's 128 default.

### Capture one-way-door contract (document at top of `mask.py`)
Mask must be **deterministic** and **never truncate** (replaces values, never
shortens/drops). `replay_capture` gets post-mask bytes; B4's serve-from-capture
applies the identical mask or content-hash matching breaks.

### Tests (`tests/test_mask.py`)
- `MaskingSpanExporter` redacts emails/keys; **idempotent** (`mask(mask(x)) ==
  mask(x)`) — B4 precondition.
- Rootless-HTTP filter drops parentless CLIENT no-GenAI span, keeps root LLM.
- Provider from `init()` retains 200 attrs on a span (`max_attributes` raised).
- Abandoned async stream force-ended + carries TTFT.
- Regression: masking never shortens an attribute string length.

### Acceptance
No unmasked bytes leave for either tier; >128-attr spans not truncated;
rootless junk absent from `/runs`; mask deterministic.

---

## PR #5 — Package consolidation (Open Q #2)

Absorb `langprobe-langchain` + `langprobe-langsmith` as extras:
- `langprobe-langchain/langprobe_langchain/` → `langprobe.integrations.langchain`,
  exposed via `pip install "langprobe[langchain]"` (extra pulls `langchain-core`).
- LangSmith shim → `pip install "langprobe[langsmith]"`.
- Keep standalone dists published one deprecation cycle (re-export from
  consolidated package). README compat matrix → extras form.
- Sequence **before** the README rewrite; not a prerequisite for #1–#4.

### Acceptance
`pip install "langprobe[langchain]"` yields the handler; standalone still works
(re-export); README matrix shows extras, not three packages.

---

## PR #6 — B4: dual-mode wrap layer + `wrap_litellm` — **GATED**

**GATED on monorepo PR #15 (replay diff engine + `replay_capture` content-hash
format).** Build the **seam** only now; do not build serve-from-capture body
until PR #15's `content_hash` format is merged and stable.

- **NEW `wrap.py`** — `Mode = Literal["observe","serve"]`,
  `content_hash(request)` (**port from PR #15 — do not invent**), observe-path
  capture emit. `wrap_openai/anthropic/litellm` are thin adapters.
- **NEW `wrappers/openai.py`, `anthropic.py`, `litellm.py`** — per-provider
  request/response normalization feeding `content_hash`.
- Wrappers emit **post-mask** bytes (downstream of B3's mask or same
  deterministic fn).
- **Highest-risk coupling:** `content_hash` must equal the server's key. Add a
  cross-repo contract test.

Do not ship until PR #15 merged + contract test pins the hash.

---

## PR #7 — B2: SDK prompt client — **DEMAND-GATED**

Build only when a design partner asks. `_Prompts` read surface already exists in
`control.py`. Sketch: `prompts.py` with `PromptClient.get(name, label, version)`
→ `Prompt.compile(**vars)` `{{var}}` substitution; SWR on-disk cache; offline
fallback. No new server work.

---

## Versioning (rides PR #1)

Additive minor **0.0.1 → 0.1.0** — `init()`, `identify()`, extras,
`IngestRun.end_user_id` are additive; no breaking changes to
`IngestClient`/`ControlClient`/`@trace`/`span`. Update **all** hard-coded
`0.0.1` literals:
- `__init__.py` `__version__`
- `pyproject.toml` `version`
- `models.py:84` `IngestBatch.sdk_version`
- `ingest.py:91` `submit_run_dict` batch `sdk_version`
- `_http.py:46` `user_agent` (`langprobe-py/0.0.1`)

No SDK release may assume unmerged server behavior. B1/A4c/A2/B3 target
already-shipped server behavior and are independent of PR #15/#17. The one
forward coupling is B4's `content_hash` — GATED.
