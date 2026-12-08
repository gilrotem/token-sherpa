"""token-sherpa configuration: the one place to set names, model tiers and the Opus whitelist.

Values come from, in order of precedence: an environment variable; your private config file
~/.claude/token-sherpa.json (or the path in TOKEN_SHERPA_CONFIG), whose keys are the names below without
the TOKEN_SHERPA_ prefix (e.g. {"OWNER": "Dana", "OPUS_OK": "builder,my-role"}; list values may be JSON
arrays); the defaults below. Keep personal names and paths in that file, not in the kit. Stdlib only.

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
    TOKEN_SHERPA_SKIP_DIRS    extra folder names check_map and catalog.py never walk into (comma list)
    TOKEN_SHERPA_READ_SKIP    basenames read_size_guard leaves to another guard you run (comma list)
    TOKEN_SHERPA_READ_SKIP_PLUGIN  when set, READ_SKIP applies only in projects whose .claude/settings
                              (.local).json enables a plugin with this name (e.g. a kernel with its own guard)

"fable" is the top tier in the author's setup. If your top tier is Opus, set TOP_MODEL=opus and
BUILD_MODEL=sonnet (or whatever your build tier is): the guard logic only compares names.
"""
from __future__ import annotations

import json
import os
import re


def _load_file() -> dict:
    path = os.environ.get("TOKEN_SHERPA_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude",
                                                                 "token-sherpa.json")
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_FILE = _load_file()


def _raw(name: str) -> str:
    v = os.environ.get(name)
    if v and v.strip():
        return v.strip()
    fv = _FILE.get(name.removeprefix("TOKEN_SHERPA_"))
    if isinstance(fv, list):
        return ",".join(str(x) for x in fv)
    return str(fv).strip() if fv is not None else ""


def _env(name: str, default: str) -> str:
    return _raw(name) or default


def _list(name: str) -> list[str]:
    return [x.strip() for x in _raw(name).split(",") if x.strip()]


OWNER = _env("TOKEN_SHERPA_OWNER", "the owner")

TOP_MODEL = _env("TOKEN_SHERPA_TOP_MODEL", "fable").lower()
BUILD_MODEL = _env("TOKEN_SHERPA_BUILD_MODEL", "opus").lower()
READ_MODEL = _env("TOKEN_SHERPA_READ_MODEL", "sonnet").lower()
MECH_MODEL = _env("TOKEN_SHERPA_MECH_MODEL", "haiku").lower()

# Agent types that may run on an explicit build-tier model. Add your own role or persona agents here
# (or via TOKEN_SHERPA_OPUS_OK). Namespaced plugin agents are written as "plugin:agent".
DEFAULT_OPUS_OK = {"builder", "opus-builder", "copywriter"}


def opus_ok() -> set[str]:
    raw = _raw("TOKEN_SHERPA_OPUS_OK")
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
SKIP_DIRS_EXTRA = {x.lower() for x in _list("TOKEN_SHERPA_SKIP_DIRS")}
READ_SKIP = {x.lower() for x in _list("TOKEN_SHERPA_READ_SKIP")}
READ_SKIP_PLUGIN = _raw("TOKEN_SHERPA_READ_SKIP_PLUGIN")


def plugin_enabled_above(path: str, plugin: str) -> bool:
    """True when the nearest .claude/settings(.local).json above path enables `plugin` (local wins)."""
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(30):
        cl = os.path.join(d, ".claude")
        if os.path.isdir(cl):
            state = None
            for name in ("settings.json", "settings.local.json"):
                try:
                    with open(os.path.join(cl, name), encoding="utf-8") as f:
                        plugins = json.load(f).get("enabledPlugins") or {}
                    for k, v in plugins.items():
                        if k.split("@", 1)[0] == plugin:
                            state = bool(v)
                except (OSError, ValueError, AttributeError):
                    pass
            if state is not None:
                return state
        parent = os.path.dirname(d)
        if parent == d:
            return False
        d = parent
    return False
