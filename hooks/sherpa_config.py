"""token-sherpa configuration: the one place to set names, model tiers and the Opus whitelist.

Every value can be overridden by an environment variable (set it in the "env" block of
~/.claude/settings.json so hooks see it), or by editing the defaults below. Stdlib only.

    TOKEN_SHERPA_OWNER        how hook messages name the person in charge     default: "the owner"
    TOKEN_SHERPA_TOP_MODEL    top planning tier (asked before a subagent uses it)  default: "fable"
    TOKEN_SHERPA_BUILD_MODEL  build tier (allowed only for whitelisted agents)     default: "opus"
    TOKEN_SHERPA_READ_MODEL   tier for reading, review, research                   default: "sonnet"
    TOKEN_SHERPA_MECH_MODEL   tier for mechanical work                             default: "haiku"
    TOKEN_SHERPA_OPUS_OK      comma list of agent types that may run on the build tier; added to the
                              defaults (prefix with "=" to replace them: "=builder,my-role")
    TOKEN_SHERPA_MODEL_ALIASES  extra words that count as naming a model in the owner's prompt, e.g.
                              "fable:פייבל,opus:אופוס" (model:alias pairs, comma separated)
    TOKEN_SHERPA_STATE        folder for per-session hook state  default: ~/.claude/hooks/state
    TOKEN_SHERPA_MAP_IGNORE   extra folder-name substrings map_register ignores (comma list)

"fable" is the top tier in the author's setup. If your top tier is Opus, set TOP_MODEL=opus and
BUILD_MODEL=sonnet (or whatever your build tier is): the guard logic only compares names.
"""
from __future__ import annotations

import os
import re


def _env(name: str, default: str) -> str:
    v = os.environ.get(name)
    return v.strip() if v and v.strip() else default


def _list(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


OWNER = _env("TOKEN_SHERPA_OWNER", "the owner")

TOP_MODEL = _env("TOKEN_SHERPA_TOP_MODEL", "fable").lower()
BUILD_MODEL = _env("TOKEN_SHERPA_BUILD_MODEL", "opus").lower()
READ_MODEL = _env("TOKEN_SHERPA_READ_MODEL", "sonnet").lower()
MECH_MODEL = _env("TOKEN_SHERPA_MECH_MODEL", "haiku").lower()

# Agent types that may run on an explicit build-tier model. Add your own role or persona agents here
# (or via TOKEN_SHERPA_OPUS_OK). Namespaced plugin agents are written as "plugin:agent".
DEFAULT_OPUS_OK = {"builder", "opus-builder", "copywriter"}


def opus_ok() -> set[str]:
    raw = os.environ.get("TOKEN_SHERPA_OPUS_OK", "").strip()
    if raw.startswith("="):
        return {x.strip().lower() for x in raw[1:].split(",") if x.strip()}
    return DEFAULT_OPUS_OK | {x.lower() for x in _list("TOKEN_SHERPA_OPUS_OK")}


def model_patterns() -> dict[str, re.Pattern]:
    """Model name -> regex that detects the owner naming it in a prompt."""
    words: dict[str, list[str]] = {TOP_MODEL: [TOP_MODEL], BUILD_MODEL: [BUILD_MODEL]}
    for pair in _list("TOKEN_SHERPA_MODEL_ALIASES"):
        if ":" in pair:
            model, alias = (p.strip() for p in pair.split(":", 1))
            if model.lower() in words and alias:
                words[model.lower()].append(alias)
    return {m: re.compile("|".join(re.escape(w) for w in ws), re.I) for m, ws in words.items()}


STATE_DIR = os.path.expanduser(_env("TOKEN_SHERPA_STATE", os.path.join("~", ".claude", "hooks", "state")))
MAP_IGNORE_EXTRA = tuple(x.lower() for x in _list("TOKEN_SHERPA_MAP_IGNORE"))
