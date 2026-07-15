"""SDK prompt client — fetch a prompt, compile ``{{vars}}``, cache offline.

Closes the loop on the existing prompt-management API: resolve a prompt by
name → version (explicit number, alias/label, or latest) over the control-plane
``/v1/prompts`` endpoints the ``ControlClient`` already speaks, compile its
template, and serve from an on-disk stale-while-revalidate cache so a control
plane blip doesn't break the calling app. No new server work.

Resolution is client-side (the server has no resolve-by-name+label endpoint):
list prompts → match ``name`` against slug/name, then pick the version by
number, by alias (``label``), or the latest.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_DEFAULT_TTL_SECONDS = 300.0


def _compile_template(template: str, values: dict[str, Any]) -> str:
    """Substitute ``{{ var }}`` placeholders; unknown ones are left intact."""

    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(values[name]) if name in values else match.group(0)

    return _PLACEHOLDER.sub(_sub, template)


@dataclass
class Prompt:
    name: str
    version: int
    template: str
    template_messages: list[dict[str, Any]] = field(default_factory=list)
    model_params: dict[str, Any] | None = None

    def compile(self, **values: Any) -> str:
        """Render the single-string template with ``{{var}}`` substitution."""
        return _compile_template(self.template, values)

    def compile_messages(self, **values: Any) -> list[dict[str, Any]]:
        """Render each message's ``content`` with ``{{var}}`` substitution."""
        out: list[dict[str, Any]] = []
        for message in self.template_messages:
            rendered = dict(message)
            content = rendered.get("content")
            if isinstance(content, str):
                rendered["content"] = _compile_template(content, values)
            out.append(rendered)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "template": self.template,
            "template_messages": self.template_messages,
            "model_params": self.model_params,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Prompt":
        return cls(
            name=data["name"],
            version=int(data["version"]),
            template=data.get("template") or "",
            template_messages=data.get("template_messages") or [],
            model_params=data.get("model_params"),
        )


def _default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )
    return Path(base) / "langprobe" / "prompts"


class PromptClient:
    """Resolve + compile prompts with an offline-tolerant cache.

    ``control`` is a ``ControlClient`` (or anything exposing a ``.prompts``
    surface with ``list()`` / ``versions(prompt_id)``); one is built lazily from
    env when omitted.
    """

    def __init__(
        self,
        *,
        control: Any = None,
        project_id: str | None = None,
        cache_dir: Any = None,
        ttl: float = _DEFAULT_TTL_SECONDS,
    ) -> None:
        self._control = control
        self._project_id = project_id
        self._ttl = ttl
        self._cache_dir = Path(cache_dir) if cache_dir else _default_cache_dir()

    # -- resolution --------------------------------------------------------

    def _control_client(self) -> Any:
        if self._control is None:
            from .control import ControlClient

            if self._project_id is None:
                raise ValueError(
                    "PromptClient needs a control client or a project_id to build one"
                )
            self._control = ControlClient(project_id=self._project_id)
        return self._control

    def get(
        self,
        name: str,
        *,
        label: str | None = "production",
        version: int | None = None,
    ) -> Prompt:
        """Fetch a prompt by name. Precedence: explicit ``version`` > ``label``
        (alias) > latest. Serves a fresh cache entry within ttl, and falls back
        to any cached entry if the control plane is unreachable."""
        cache_key = f"{name}::{'' if version is None else version}::{label or ''}"
        cached = self._read_cache(cache_key)
        if cached is not None and self._fresh(cached):
            return Prompt.from_dict(cached["prompt"])

        try:
            prompt = self._fetch(name, label=label, version=version)
        except Exception:
            if cached is not None:  # offline fallback: serve stale
                return Prompt.from_dict(cached["prompt"])
            raise

        self._write_cache(cache_key, prompt)
        return prompt

    def _fetch(self, name: str, *, label: str | None, version: int | None) -> Prompt:
        prompts = self._control_client().prompts
        prompt_id = self._resolve_prompt_id(prompts.list(), name)
        versions = prompts.versions(prompt_id)
        chosen = self._select_version(versions, name, label=label, version=version)
        return Prompt(
            name=name,
            version=int(chosen["version"]),
            template=chosen.get("template") or "",
            template_messages=chosen.get("template_messages") or [],
            model_params=chosen.get("model_params"),
        )

    @staticmethod
    def _resolve_prompt_id(prompts: list[dict[str, Any]], name: str) -> Any:
        for p in prompts:
            if p.get("slug") == name or p.get("name") == name:
                return p.get("id")
        raise KeyError(f"no prompt named {name!r}")

    @staticmethod
    def _select_version(
        versions: list[dict[str, Any]],
        name: str,
        *,
        label: str | None,
        version: int | None,
    ) -> dict[str, Any]:
        if version is not None:
            for v in versions:
                if int(v["version"]) == version:
                    return v
            raise KeyError(f"prompt {name!r} has no version {version}")
        if label:
            labelled = [v for v in versions if label in (v.get("aliases") or [])]
            if labelled:
                return max(labelled, key=lambda v: int(v["version"]))
            raise KeyError(f"prompt {name!r} has no version aliased {label!r}")
        if not versions:
            raise KeyError(f"prompt {name!r} has no versions")
        return max(versions, key=lambda v: int(v["version"]))

    # -- cache -------------------------------------------------------------

    def _cache_path(self, cache_key: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", cache_key)
        return self._cache_dir / f"{safe}.json"

    def _read_cache(self, cache_key: str) -> dict[str, Any] | None:
        path = self._cache_path(cache_key)
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None

    def _fresh(self, entry: dict[str, Any]) -> bool:
        return (time.time() - float(entry.get("fetched_at", 0))) < self._ttl

    def _write_cache(self, cache_key: str, prompt: Prompt) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {"fetched_at": time.time(), "prompt": prompt.to_dict()}
            self._cache_path(cache_key).write_text(json.dumps(payload))
        except OSError:
            # a cache write failure must never break the caller
            pass
