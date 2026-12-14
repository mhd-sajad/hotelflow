"""Prompt management (SPEC §9.3, CLAUDE.md §5.5).

Prompts live in Langfuse prompt management, fetched by label (``LANGFUSE_PROMPT_LABEL``, default
``production``) and cached. ``prompts/<name>.yaml`` in git is the fallback, used when Langfuse is
off or unreachable. Every generation records which one it used: ``prompt_version`` is the
Langfuse version number, or ``git-<n>`` for the fallback.

``uv run python -m hotelflow.llm.prompts sync [--label production]`` uploads the git copies to
Langfuse as a new version when the text changed.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from hotelflow.llm import tracing

log = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
CACHE_TTL_SECONDS = 300
_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str  # Langfuse version number, or "git-<n>"
    source: str  # "langfuse" | "git"
    messages: list[dict[str, str]]
    config: dict[str, Any] = field(default_factory=dict)
    langfuse_prompt: Any | None = None  # links the generation to the prompt in Langfuse

    def compile(self, **variables: str) -> list[dict[str, str]]:
        """Fill ``{{var}}`` placeholders. Unknown placeholders are an error (no silent gaps)."""

        def sub(match: re.Match[str]) -> str:
            key = match.group(1)
            if key not in variables:
                raise KeyError(f"prompt {self.name!r} needs variable {key!r}")
            return str(variables[key])

        return [{"role": m["role"], "content": _VAR.sub(sub, m["content"])} for m in self.messages]


@lru_cache(maxsize=32)
def load_git_prompt(name: str) -> Prompt:
    data = yaml.safe_load((PROMPTS_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    return Prompt(
        name=data["name"],
        version=f"git-{data['version']}",
        source="git",
        messages=[{"role": m["role"], "content": m["content"]} for m in data["messages"]],
        config=data.get("config") or {},
    )


def get_prompt(name: str, *, label: str | None = None) -> Prompt:
    """The prompt by label from Langfuse (cached by the SDK), else the git fallback."""
    fallback = load_git_prompt(name)
    if not tracing.tracing_enabled():
        return fallback
    label = label or os.environ.get("LANGFUSE_PROMPT_LABEL", "production")
    try:
        client = tracing.langfuse().get_prompt(  # type: ignore[call-overload]
            name,
            label=label,
            type="chat",
            cache_ttl_seconds=CACHE_TTL_SECONDS,
            fallback=fallback.messages,
            max_retries=1,
            fetch_timeout_seconds=3,
        )
    except Exception:  # Langfuse down must never take the agent down
        log.warning("Langfuse prompt %s unavailable; using git fallback", name, exc_info=True)
        return fallback
    if getattr(client, "is_fallback", False):
        return fallback
    return Prompt(
        name=name,
        version=str(client.version),
        source="langfuse",
        messages=[{"role": m["role"], "content": m["content"]} for m in client.prompt],
        config=dict(client.config or {}),
        langfuse_prompt=client,
    )


def sync(label: str = "production") -> list[str]:
    """Upload each git prompt whose text differs from the Langfuse version under ``label``."""
    lf = tracing.langfuse()
    changed: list[str] = []
    for path in sorted(PROMPTS_DIR.glob("*.yaml")):
        local = load_git_prompt(path.stem)
        try:
            remote = lf.get_prompt(local.name, label=label, type="chat", cache_ttl_seconds=0)
            same = [dict(m) for m in remote.prompt] == local.messages
        except Exception:
            same = False
        if same:
            continue
        lf.create_prompt(  # type: ignore[call-overload]
            name=local.name,
            type="chat",
            prompt=local.messages,
            labels=[label],
            config={**local.config, "git_version": local.version},
            commit_message=f"sync from prompts/{path.name} ({local.version})",
        )
        changed.append(local.name)
    lf.flush()
    return changed


def _main() -> None:
    parser = argparse.ArgumentParser(description="Prompt management helpers")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="upload git prompts to Langfuse")
    s.add_argument("--label", default="production", choices=["production", "staging"])
    args = parser.parse_args()
    if not tracing.tracing_enabled():
        raise SystemExit("Set LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY first.")
    changed = sync(args.label)
    print("updated:", ", ".join(changed) if changed else "nothing (all up to date)")


if __name__ == "__main__":
    _main()
