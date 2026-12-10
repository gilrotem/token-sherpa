"""Once-per-session keys, used by map_register so that its unmapped-folder reminder fires once per folder.
Keys live per session in <state dir>/bumps-<session>.json (sherpa_config); recording a new key also removes
files in the state dir older than three days."""
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402

DIR = cfg.STATE_DIR


def _path(session: str) -> str:
    safe = "".join(c for c in (session or "nosession") if c.isalnum() or c in "-_")[:80]
    return os.path.join(DIR, f"bumps-{safe}.json")


def first_time(session: str, *parts: str) -> bool:
    """True the first time this key is seen in this session (and records it); False after."""
    os.makedirs(DIR, exist_ok=True)
    key = hashlib.sha1("\x1f".join(parts).encode("utf-8", "replace")).hexdigest()[:16]
    p = _path(session)
    try:
        seen = json.load(open(p, encoding="utf-8"))
    except Exception:
        seen = {}
    if key in seen:
        return False
    seen[key] = int(time.time())
    with open(p, "w", encoding="utf-8") as f:
        json.dump(seen, f)
    _cleanup()
    return True


def _cleanup() -> None:
    cutoff = time.time() - 3 * 86400
    for name in os.listdir(DIR):
        fp = os.path.join(DIR, name)
        try:
            if os.path.getmtime(fp) < cutoff:
                os.remove(fp)
        except OSError:
            pass
