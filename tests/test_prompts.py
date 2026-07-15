"""B2 — SDK prompt client.

Resolves a prompt by name → version (explicit number, alias/label, or latest)
over the existing control-plane endpoints, compiles ``{{vars}}``, and serves
from an on-disk stale-while-revalidate cache with offline fallback. No new
server work — consumes what the control plane already serves.
"""

from __future__ import annotations

import pytest

from langprobe.errors import LangprobeHTTPError
from langprobe.prompts import Prompt, PromptClient


class _FakePromptsSurface:
    def __init__(self, prompts, versions, *, fail=False):
        self._prompts = prompts
        self._versions = versions
        self.fail = fail
        self.list_calls = 0

    def list(self):
        self.list_calls += 1
        if self.fail:
            raise LangprobeHTTPError(503, "down", "/v1/prompts")
        return self._prompts

    def versions(self, prompt_id):
        if self.fail:
            raise LangprobeHTTPError(503, "down", f"/v1/prompts/{prompt_id}/versions")
        return self._versions


class _FakeControl:
    def __init__(self, surface):
        self.prompts = surface


def _control(*, fail=False):
    prompts = [
        {"id": "p1", "slug": "greeting", "name": "greeting", "latest_version": 2}
    ]
    versions = [
        {"version": 1, "template": "Hi", "aliases": [], "model_params": None},
        {
            "version": 2,
            "template": "Hello {{name}}",
            "template_messages": [{"role": "human", "content": "Hello {{name}}"}],
            "aliases": ["production"],
            "model_params": {"temperature": 0},
        },
    ]
    return _FakeControl(_FakePromptsSurface(prompts, versions, fail=fail))


# --- resolution -----------------------------------------------------------


def test_get_by_name_returns_latest_version(tmp_path):
    client = PromptClient(control=_control(), cache_dir=tmp_path)
    prompt = client.get("greeting")
    assert isinstance(prompt, Prompt)
    assert prompt.version == 2
    assert prompt.template == "Hello {{name}}"


def test_get_by_label_resolves_alias(tmp_path):
    client = PromptClient(control=_control(), cache_dir=tmp_path)
    assert client.get("greeting", label="production").version == 2


def test_get_by_explicit_version(tmp_path):
    client = PromptClient(control=_control(), cache_dir=tmp_path)
    prompt = client.get("greeting", version=1)
    assert prompt.version == 1
    assert prompt.template == "Hi"


def test_unknown_prompt_raises(tmp_path):
    client = PromptClient(control=_control(), cache_dir=tmp_path)
    with pytest.raises(KeyError):
        client.get("nonexistent")


def test_unknown_label_raises(tmp_path):
    client = PromptClient(control=_control(), cache_dir=tmp_path)
    with pytest.raises(KeyError):
        client.get("greeting", label="staging")


# --- compile --------------------------------------------------------------


def test_compile_substitutes_vars(tmp_path):
    prompt = PromptClient(control=_control(), cache_dir=tmp_path).get("greeting")
    assert prompt.compile(name="Ada") == "Hello Ada"


def test_compile_leaves_unknown_placeholders_intact(tmp_path):
    prompt = PromptClient(control=_control(), cache_dir=tmp_path).get("greeting")
    assert prompt.compile() == "Hello {{name}}"


def test_compile_messages_substitutes_in_each_message(tmp_path):
    prompt = PromptClient(control=_control(), cache_dir=tmp_path).get("greeting")
    msgs = prompt.compile_messages(name="Ada")
    assert msgs == [{"role": "human", "content": "Hello Ada"}]


# --- cache + offline fallback ---------------------------------------------


def test_cache_hit_avoids_network(tmp_path):
    control = _control()
    client = PromptClient(control=control, cache_dir=tmp_path)
    client.get("greeting")
    first = control.prompts.list_calls
    client.get("greeting")  # within ttl → served from cache
    assert control.prompts.list_calls == first


def test_offline_fallback_serves_stale_cache(tmp_path):
    # first, a good fetch populates the cache
    PromptClient(control=_control(), cache_dir=tmp_path).get("greeting")
    # then a client whose control is down still serves the cached prompt
    offline = PromptClient(control=_control(fail=True), cache_dir=tmp_path, ttl=0)
    prompt = offline.get("greeting")
    assert prompt.version == 2


def test_no_cache_and_network_down_raises(tmp_path):
    offline = PromptClient(control=_control(fail=True), cache_dir=tmp_path)
    with pytest.raises(LangprobeHTTPError):
        offline.get("greeting")
