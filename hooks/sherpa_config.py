"""token-sherpa configuration: the one place to set names, the top model and the guards' lists.

Values come from, in order of precedence: an environment variable; your private config file
~/.claude/token-sherpa.json (or the path in TOKEN_SHERPA_CONFIG), whose keys are the names below without
the TOKEN_SHERPA_ prefix (e.g. {"OWNER": "Dana", "SKIP_DIRS": ["moodboards"]}; list values may be JSON
arrays); the defaults below. Keep personal names and paths in that file, not in the kit. Stdlib only.

    TOKEN_SHERPA_OWNER        how hook messages name the person in charge     default: "the owner"
    TOKEN_SHERPA_TOP_MODEL    the model a subagent or new session asks before using  default: "fable"
    TOKEN_SHERPA_CONTEXT_SOFT  context tokens past which a session takes no new task  default: 330000
    TOKEN_SHERPA_CONTEXT_HARD  context tokens past which new subagents are refused and the session is
                              stopped once to record state and hand over               default: 360000
    TOKEN_SHERPA_STATE        folder for per-session hook state  default: ~/.claude/hooks/state
    TOKEN_SHERPA_MAP_IGNORE   extra folder-name substrings map_register ignores (comma list)
    TOKEN_SHERPA_SKIP_DIRS    extra folder names check_map and catalog.py never walk into (comma list)
    TOKEN_SHERPA_READ_SKIP    basenames read_size_guard leaves to another guard you run (comma list)
    TOKEN_SHERPA_READ_SKIP_PLUGIN  when set, READ_SKIP applies only in projects whose .claude/settings
                              (.local).json enables a plugin with this name (e.g. a kernel with its own guard)

No model is tied to a role: every subagent names its model, chosen for the task. "fable" is the top model
in the author's setup; set TOP_MODEL to yours. The guard only compares names.
"""
from __future__ import annotations

import json
import os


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



def _int(name: str, default: int) -> int:
    raw = _raw(name).lower().replace("_", "").replace(",", "")
    try:
        return int(float(raw[:-1]) * 1000) if raw.endswith("k") else int(raw) if raw else default
    except ValueError:
        return default


CONTEXT_SOFT = _int("TOKEN_SHERPA_CONTEXT_SOFT", 330_000)  # near the end of a 400K window:
# a session starts at ~90K of tools and instructions, so a lower limit hands work over long before it is needed
CONTEXT_HARD = max(_int("TOKEN_SHERPA_CONTEXT_HARD", 360_000), CONTEXT_SOFT)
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
