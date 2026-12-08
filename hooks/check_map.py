"""SessionStart hook and CLI: report a project's MAP.md problems, silent when clean or when there is no MAP.

Routing map. Resolves MAP.md by walking up from cwd (stops at a folder holding .git or
_template, or at home). Reads backticked tokens in the second table column of MAP.md and MAP.local.md and
reports: paths that do not exist, combined size over 8,192 bytes, and for rows pointing at */CATALOG.md
images in that folder newer than the catalog. As a hook (stdin JSON) it emits SessionStart
additionalContext; as a CLI (`python check_map.py [dir]`) it prints the same lines. Skipped when
CHECK_MAP_DONE=1 (a project boot script already ran it). Fails open: any error prints nothing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from routing_lib import (IMAGE_EXT, MAP_CAP, find_map, is_placeholder, map_files, map_tokens,  # noqa: E402
                         resolve_token, token_exists)

import sherpa_config as cfg  # noqa: E402

CATALOG = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "routing",
                                       "catalog.py")).replace("\\", "/")
SKIP_DIRS = {"verify", ".secrets", "node_modules", ".git"} | cfg.SKIP_DIRS_EXTRA
MAX_BROKEN = 6


def newer_images(folder: str, than: float) -> int:
    n = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith(IMAGE_EXT):
                try:
                    if os.path.getmtime(os.path.join(root, f)) > than:
                        n += 1
                except OSError:
                    pass
    return n


def check(start: str) -> list[str]:
    mp = find_map(start)
    if not mp:
        return []
    root = os.path.dirname(mp)
    issues: list[str] = []
    broken: list[str] = []
    seen = set()
    for tok in map_tokens(mp):
        if tok in seen or is_placeholder(tok):
            continue
        seen.add(tok)
        if not token_exists(root, tok):
            broken.append(tok)
            continue
        if os.path.basename(tok.rstrip("/")).upper() == "CATALOG.MD":
            cat = resolve_token(root, tok)
            n = newer_images(os.path.dirname(cat), os.path.getmtime(cat))
            if n:
                issues.append(f"Stale catalog: {tok} ({n} newer image{'s' if n > 1 else ''}); "
                              f"run python {CATALOG} {os.path.dirname(tok) or '.'}")
    for tok in broken[:MAX_BROKEN]:
        issues.insert(0, f"MAP broken: {tok}")
    if len(broken) > MAX_BROKEN:
        issues.insert(MAX_BROKEN, f"MAP broken: +{len(broken) - MAX_BROKEN} more")
    size = sum(os.path.getsize(f) for f in map_files(mp))
    if size > MAP_CAP:
        issues.append(f"MAP over 8KB ({size}B): fold rows into folder or catalog rows")
    if issues:
        rel = os.path.relpath(mp, start).replace("\\", "/") if start else mp
        issues.insert(0, f"MAP check ({rel}):")
    return issues


def main() -> None:
    if os.environ.get("CHECK_MAP_DONE") == "1":
        return
    if len(sys.argv) > 1:
        lines = check(os.path.abspath(sys.argv[1]))
        hook = False
    elif not sys.stdin.isatty():
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        lines = check(data.get("cwd") or os.getcwd())
        hook = True
    else:
        lines = check(os.getcwd())
        hook = False
    if not lines:
        return
    if hook:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                 "additionalContext": "\n".join(lines)}}))
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
