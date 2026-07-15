"""B4 — depth-tier wrappers: wrap_openai / wrap_anthropic / wrap_litellm.

Uses fake provider clients (no network, no SDKs installed) to prove the
observe→serve flip: record real responses in observe mode, then serve them
back on a matching request without calling the provider.
"""

from __future__ import annotations

import pytest

from langprobe.replay import CaptureStore, ReplayMiss
from langprobe.wrap import wrap_anthropic, wrap_litellm, wrap_openai


# --- fake provider clients (mimic the call-path shape only) ----------------


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeChatCompletion:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class _FakeCompletions:
    def __init__(self, responder):
        self._responder = responder

    def create(self, **kwargs):
        return _FakeChatCompletion(self._responder(kwargs))


class _FakeChat:
    def __init__(self, responder):
        self.completions = _FakeCompletions(responder)


class _FakeOpenAI:
    def __init__(self, responder):
        self.chat = _FakeChat(responder)
        self.other_attr = "delegated"


# --- wrap_openai ----------------------------------------------------------


def test_wrap_openai_observe_calls_through_and_records():
    calls = []

    def responder(kwargs):
        calls.append(kwargs["messages"])
        return "hello there"

    store = CaptureStore()
    client = wrap_openai(_FakeOpenAI(responder), mode="observe", capture=store)

    resp = client.chat.completions.create(
        model="gpt-4o", temperature=0.0, messages=[{"role": "user", "content": "hi"}]
    )
    assert resp.choices[0].message.content == "hello there"
    assert len(calls) == 1
    assert len(store) == 1


def test_wrap_openai_delegates_unwrapped_attributes():
    client = wrap_openai(_FakeOpenAI(lambda k: "x"), mode="observe")
    assert client.other_attr == "delegated"


def test_wrap_openai_serve_returns_capture_without_calling_provider():
    store = CaptureStore()
    live = wrap_openai(
        _FakeOpenAI(lambda k: "recorded-answer"), mode="observe", capture=store
    )
    req = dict(
        model="gpt-4o", temperature=0.0, messages=[{"role": "user", "content": "q"}]
    )
    live.chat.completions.create(**req)

    def boom(kwargs):
        raise AssertionError("serve must not hit the provider")

    served = wrap_openai(_FakeOpenAI(boom), mode="serve", capture=store)
    resp = served.chat.completions.create(**req)
    assert resp.choices[0].message.content == "recorded-answer"


def test_wrap_openai_serve_miss_raises():
    served = wrap_openai(
        _FakeOpenAI(lambda k: "x"), mode="serve", capture=CaptureStore()
    )
    with pytest.raises(ReplayMiss):
        served.chat.completions.create(
            model="gpt-4o", temperature=0.0, messages=[{"role": "user", "content": "?"}]
        )


# --- wrap_anthropic -------------------------------------------------------


class _FakeTextBlock:
    def __init__(self, text):
        self.text = text


class _FakeAnthropicResponse:
    def __init__(self, text):
        self.content = [_FakeTextBlock(text)]


class _FakeMessages:
    def __init__(self, responder):
        self._responder = responder

    def create(self, **kwargs):
        return _FakeAnthropicResponse(self._responder(kwargs))


class _FakeAnthropic:
    def __init__(self, responder):
        self.messages = _FakeMessages(responder)


def test_wrap_anthropic_observe_then_serve():
    store = CaptureStore()
    req = dict(
        model="claude-3-5-sonnet",
        temperature=0.0,
        messages=[{"role": "user", "content": "hi"}],
    )
    live = wrap_anthropic(
        _FakeAnthropic(lambda k: "claude-says-hi"), mode="observe", capture=store
    )
    live.messages.create(**req)

    served = wrap_anthropic(
        _FakeAnthropic(lambda k: (_ for _ in ()).throw(AssertionError("no call"))),
        mode="serve",
        capture=store,
    )
    resp = served.messages.create(**req)
    assert resp.content[0].text == "claude-says-hi"


# --- wrap_litellm (module-level patch) ------------------------------------


class _FakeLiteLLM:
    def __init__(self, responder):
        self._responder = responder

    def completion(self, **kwargs):
        return _FakeChatCompletion(self._responder(kwargs))


def test_wrap_litellm_patches_completion_and_records():
    fake = _FakeLiteLLM(lambda k: "litellm-answer")
    store = wrap_litellm(mode="observe", capture=CaptureStore(), _module=fake)
    resp = fake.completion(
        model="gpt-4o", temperature=0.0, messages=[{"role": "user", "content": "hi"}]
    )
    assert resp.choices[0].message.content == "litellm-answer"
    assert len(store) == 1


def test_wrap_litellm_missing_library_is_actionable():
    import langprobe

    with pytest.raises(langprobe.LangprobeError, match=r"langprobe\[litellm\]"):
        wrap_litellm(mode="observe", _module=None, _import=_raise_module_not_found)


def _raise_module_not_found():
    raise ModuleNotFoundError("No module named 'litellm'")
