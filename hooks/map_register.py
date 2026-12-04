"""PostToolUse hook on Write (routing map): a file written in a folder no MAP row covers gets one
reminder per folder per session to consider a MAP row.

MAP.md resolves from cwd (routing_lib.find_map). Coverage, from MAP.md + MAP.local.md column 2: a token ending
in / covers that folder and its subfolders; a file token covers only that file. Silent when no MAP resolves,
when the file is outside the MAP's root or at the root itself, and in ignored folders (src, app, components,
lib, tests, tmp, build, dist, .claude, verify, node_modules, any name containing "scratch", plus substrings
from TOKEN_SHERPA_MAP_IGNORE). Fails open: any error prints nothing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402
from routing_lib import find_map, is_placeholder, map_tokens, norm_rel, resolve_token  # noqa: E402

IGNORE = {"src", "app", "components", "lib", "tests", "tmp", "build", "dist", ".claude", "verify",
          "node_modules"}
IGNORE_SUB = ("scratch",) + cfg.MAP_IGNORE_EXTRA


def covered(root: str, folder_rel: str, file_rel: str, tokens: list[str]) -> bool:
    for tok in tokens:
        if is_placeholder(tok):
            continue
        rel = norm_rel(resolve_token(root, tok), root)
        if rel is None:
            continue
        if tok.rstrip().endswith(("/", "\\")):
            if rel == "" or folder_rel == rel or folder_rel.startswith(rel + "/"):
                return True
        elif rel.lower() == file_rel.lower():
            return True
    return False


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if data.get("tool_name") != "Write":
        return
    path = str((data.get("tool_input") or {}).get("file_path") or "")
    cwd = data.get("cwd") or os.getcwd()
    if not path:
        return
    path = os.path.abspath(path if os.path.isabs(path) else os.path.join(cwd, path))
    mp = find_map(cwd)
    if not mp:
        return
    root = os.path.dirname(mp)
    file_rel = norm_rel(path, root)
    if not file_rel or "/" not in file_rel:
        return                                   # outside the MAP's root, or a root-level file
    folder_rel = file_rel.rsplit("/", 1)[0]
    for part in folder_rel.lower().split("/"):
        if part in IGNORE or any(s in part for s in IGNORE_SUB):
            return
    if covered(root, folder_rel, file_rel, map_tokens(mp)):
        return
    from bump_state import first_time
    if not first_time(data.get("session_id") or "", "map-register", os.path.normcase(os.path.join(root, folder_rel))):
        return
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": (
        f"New folder {folder_rel}/ is not in MAP.md. Add a row only if this is a new recurring kind of "
        f"thing {cfg.OWNER} will ask for by name.")}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
