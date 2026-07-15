"""``langprobe.init()`` — four lines to a trace tree.

Assembles an OTel tracer provider + OTLP/protobuf exporter + OpenInference
instrumentors into one call, pointed at ingest-api's ``/v1/traces`` with the
langprobe API key. This is the **breadth tier** (Premise #4): OI instrumentors
emit OTel spans straight out the exporter. It does not replace ``@trace`` /
``IngestClient`` (the native, httpx-only write path) — both coexist.

All ``opentelemetry.*`` imports are **lazy/local** so ``import langprobe`` keeps
working with only ``httpx`` installed; the OTel SDK is the optional ``otel``
extra. ``init()`` raises a clear, actionable error when that extra is missing
or when a named instrumentation's extra is absent.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from . import _instrumentations
from ._http import env_first, normalize_host
from .errors import LangprobeError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from opentelemetry.sdk.trace import TracerProvider

logger = logging.getLogger("langprobe")

_DEFAULT_ENDPOINT = "http://localhost:7080"
_DEFAULT_SERVICE_NAME = "langprobe-app"

# Module-global bookkeeping for shutdown() + idempotent re-instrumentation.
_PROVIDER: "TracerProvider | None" = None
_INSTRUMENTORS: dict[str, Any] = {}


# --- config resolution (pure) --------------------------------------------


def _resolve_api_key(api_key: str | None) -> str | None:
    return api_key or env_first("LANGPROBE_API_KEY", "LANGPROBE_INGEST_KEY")


def _resolve_endpoint(endpoint: str | None) -> str:
    return (
        endpoint
        or env_first("LANGPROBE_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT")
        or _DEFAULT_ENDPOINT
    )


def _traces_url(endpoint: str) -> str:
    """Point the exporter at ``<endpoint>/v1/traces`` without double-appending.

    Accepts an endpoint given with or without the ``/v1/traces`` suffix and
    with or without a trailing slash.
    """
    host = normalize_host(endpoint)
    if host.endswith("/v1/traces"):
        return host
    return f"{host}/v1/traces"


def _auth_headers(api_key: str | None, extra: dict[str, str] | None) -> dict[str, str]:
    """Both header shapes the server accepts (``X-Api-Key`` takes precedence)."""
    headers = dict(extra or {})
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        headers["X-Api-Key"] = api_key
    return headers


# --- OTel wiring (lazy imports live below) --------------------------------


def _build_exporter(traces_url: str, headers: dict[str, str]) -> Any:
    """Construct the OTLP/protobuf HTTP span exporter.

    Isolated so tests can substitute an in-memory exporter and so the OTel
    import stays lazy. Raises ``ModuleNotFoundError`` when the ``otel`` extra
    is absent — ``init()`` translates that into an actionable message.
    """
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(endpoint=traces_url, headers=headers)


def _identity_processor() -> Any:
    """A ``SpanProcessor`` that stamps the current ``identify()`` identity onto
    the trace **root span** using the keys the server reads. No-op when no
    identity is active or when the span has a parent (children are not stamped).
    """
    from opentelemetry.sdk.trace import SpanProcessor

    from . import identity as _identity

    class _IdentityStampProcessor(SpanProcessor):
        def on_start(self, span: Any, parent_context: Any = None) -> None:
            if span.parent is not None:
                return
            ident = _identity.current_identity()
            if ident is None:
                return
            if ident.end_user_id is not None:
                span.set_attribute(_identity.ATTR_END_USER_ID, ident.end_user_id)
            if ident.session_id is not None:
                span.set_attribute(_identity.ATTR_SESSION_ID, ident.session_id)
            for key, value in _identity.flatten_metadata(ident.end_user_metadata):
                span.set_attribute(key, value)

        def on_end(self, span: Any) -> None:  # noqa: D102 - stamping is on_start
            pass

        def shutdown(self) -> None:  # noqa: D102
            pass

        def force_flush(self, timeout_millis: int = 30_000) -> bool:  # noqa: D102
            return True

    return _IdentityStampProcessor()


def _wrap_exporter(inner: Any, mask: Any, filter_rootless_http: bool) -> Any:
    """Wrap the OTLP exporter so masking + rootless-HTTP filtering run on the
    final export batch — the one place guaranteed to see the bytes for BOTH
    tiers. ``ReadableSpan`` is read-only, so masking proxies each span with a
    masked attribute view rather than mutating it.
    """
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

    from . import mask as mask_mod

    class _MaskedSpan:
        def __init__(self, span: Any, attributes: dict[str, Any]) -> None:
            self._span = span
            self._attributes = attributes

        @property
        def attributes(self) -> dict[str, Any]:
            return self._attributes

        def __getattr__(self, name: str) -> Any:
            return getattr(self._span, name)

    class _Wrapping(SpanExporter):
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def shutdown(self) -> None:
            self._inner.shutdown()

        def force_flush(self, timeout_millis: int = 30_000) -> bool:
            return self._inner.force_flush(timeout_millis)

    class _FilterExporter(_Wrapping):
        def export(self, spans: Any) -> Any:
            kept = [s for s in spans if not mask_mod.is_rootless_http_span(s)]
            if not kept:
                return SpanExportResult.SUCCESS
            return self._inner.export(kept)

    class _MaskExporter(_Wrapping):
        def __init__(self, inner: Any, hook: Any) -> None:
            super().__init__(inner)
            self._hook = hook

        def export(self, spans: Any) -> Any:
            masked = [
                _MaskedSpan(
                    s, {k: self._hook(k, v) for k, v in (s.attributes or {}).items()}
                )
                for s in spans
            ]
            return self._inner.export(masked)

    exporter = inner
    if filter_rootless_http:
        exporter = _FilterExporter(exporter)
    hook = mask_mod.normalize_mask(mask)
    if hook is not None:
        exporter = _MaskExporter(exporter, hook)
    return exporter


def init(
    *,
    api_key: str | None = None,
    endpoint: str | None = None,
    instrumentations: list[str] | None = None,
    service_name: str | None = None,
    headers: dict[str, str] | None = None,
    resource_attributes: dict[str, str] | None = None,
    processor: str = "batch",
    mask: Any | None = None,
    filter_rootless_http: bool = True,
    max_attributes: int = 512,
    set_global: bool = True,
) -> "TracerProvider":
    """Wire OTel + OpenInference and start exporting to ``/v1/traces``.

    ``processor="batch"`` (prod) buffers spans; ``processor="simple"`` exports
    synchronously — use it in short-lived scripts/examples so spans flush
    before the process exits. ``mask`` (B3) masks attribute values before they
    leave the process; ``filter_rootless_http`` drops junk parentless HTTP
    spans; ``max_attributes`` raises OTel's 128/span cap so rich LLM spans are
    not silently truncated. Returns the provider; a module-global reference
    powers ``shutdown()``.
    """
    global _PROVIDER

    api_key = _resolve_api_key(api_key)
    traces_url = _traces_url(_resolve_endpoint(endpoint))
    auth_headers = _auth_headers(api_key, headers)

    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import SpanLimits, TracerProvider
        from opentelemetry.sdk.trace.export import (
            BatchSpanProcessor,
            SimpleSpanProcessor,
        )

        exporter = _build_exporter(traces_url, auth_headers)
        exporter = _wrap_exporter(exporter, mask, filter_rootless_http)
    except ModuleNotFoundError as exc:
        raise LangprobeError(
            'langprobe.init(...) needs the OTel exporter: pip install "langprobe[otel]"'
        ) from exc

    resource = Resource.create(
        {
            "service.name": service_name or _DEFAULT_SERVICE_NAME,
            **(resource_attributes or {}),
        }
    )
    provider = TracerProvider(
        resource=resource, span_limits=SpanLimits(max_attributes=max_attributes)
    )

    # Always on: stamps identify() identity onto root spans (cheap no-op when
    # no identity is set). Registered before the exporter so the stamp is in
    # place by the time the span ends.
    provider.add_span_processor(_identity_processor())

    processor_cls = SimpleSpanProcessor if processor == "simple" else BatchSpanProcessor
    provider.add_span_processor(processor_cls(exporter))

    _load_instrumentations(instrumentations, provider)

    if set_global:
        from opentelemetry import trace as trace_api

        trace_api.set_tracer_provider(provider)

    _PROVIDER = provider
    return provider


def _load_instrumentations(names: list[str] | None, provider: "TracerProvider") -> None:
    for name in names or []:
        key = _instrumentations._canonical(name)
        if key in _INSTRUMENTORS:
            logger.warning(
                "langprobe: instrumentation %r already active; skipping "
                "re-instrumentation",
                name,
            )
            continue
        instrumentor = _instrumentations.resolve(name)
        instrumentor.instrument(tracer_provider=provider)
        _INSTRUMENTORS[key] = instrumentor


def shutdown(timeout_millis: int = 30_000) -> None:
    """Flush + shut down the provider ``init()`` created. Idempotent."""
    global _PROVIDER

    for instrumentor in _INSTRUMENTORS.values():
        try:
            instrumentor.uninstrument()
        except Exception:  # noqa: BLE001 - teardown is best-effort
            pass
    _INSTRUMENTORS.clear()

    provider = _PROVIDER
    _PROVIDER = None
    if provider is None:
        return
    try:
        provider.shutdown()
    except Exception:  # noqa: BLE001 - teardown is best-effort
        pass
