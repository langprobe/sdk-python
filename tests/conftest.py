"""Shared test fixtures.

The OTel-facing tests all touch process-global state (the global tracer
provider and langprobe's module-level ``init()`` bookkeeping). Reset it
around every test so ordering never matters.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _clean_langprobe_env(monkeypatch):
    """Strip langprobe/OTel env vars so tests are hermetic."""
    for var in (
        "LANGPROBE_API_KEY",
        "LANGPROBE_INGEST_KEY",
        "LANGPROBE_ENDPOINT",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
    ):
        monkeypatch.delenv(var, raising=False)
    yield


@pytest.fixture(autouse=True)
def _reset_otel_state():
    """Tear down any provider ``init()`` registered, before and after."""
    from langprobe import otel

    otel.shutdown()
    yield
    otel.shutdown()
