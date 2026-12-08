"""Search-streak hook (routing map): a run of searches with nothing read gets a nudge, then a stop.

Events: PreToolUse on Glob|Grep|Bash|PowerShell counts a search; PostToolUse on Read|Edit|Write,
UserPromptSubmit, and a shell command that reads a named file (routing_lib.bash_reads_file: cat, head, tail,
sed, Get-Content, diff, jq, grep on a file), reset the count. A command that both reads and searches is a
read. State per session_id in <state dir>/streak-<session>.json.
Counted (routing_lib.tool_is_search): Glob and Grep, except a path that is a single existing file or lies in
a code tree (src/, app/, components/, lib/, wp-content/themes|plugins/, node_modules/); shell commands whose
pipeline head is find, ls, dir, tree, rg, grep, Get-ChildItem, gci or Select-String (a grep on a named file
and anything with ssh or wp excluded). One command counts once. Calls carrying agent_id (subagents) are
exempt and never reset. Count 3-5: additionalContext; 6 and over: deny with the same text.
Fails open: any error allows the call.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402
from routing_lib import bash_reads_file, tool_is_search  # noqa: E402

STATE = cfg.STATE_DIR
WARN, STOP = 3, 6


def state_path(session: str) -> str:
    safe = "".join(c for c in (session or "nosession") if c.isalnum() or c in "-_")[:80]
    return os.path.join(STATE, f"streak-{safe}.json")


def load(p: str) -> int:
    try:
        return int(json.load(open(p, encoding="utf-8")).get("count", 0))
    except Exception:
        return 0


def save(p: str, n: int) -> None:
    os.makedirs(STATE, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"count": n, "at": int(time.time())}, f)


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if data.get("agent_id"):
        return
    event = data.get("hook_event_name") or ""
    p = state_path(data.get("session_id") or "")
    tool = data.get("tool_name") or ""
    if event == "UserPromptSubmit" or (event == "PostToolUse" and tool in ("Read", "Edit", "Write")):
        if os.path.exists(p):
            save(p, 0)
        return
    if event != "PreToolUse":
        return
    ti = data.get("tool_input") or {}
    if tool in ("Bash", "PowerShell") and bash_reads_file(str(ti.get("command") or ""),
                                                          data.get("cwd") or os.getcwd()):
        if os.path.exists(p):
            save(p, 0)
        return
    if not tool_is_search(tool, data.get("tool_input") or {}, data.get("cwd") or os.getcwd()):
        return
    n = load(p) + 1
    save(p, n)
    if n < WARN:
        return
    text = (f"{n} searches in a row without reading anything. Check MAP.md if this project has one, "
            f"or ask {cfg.OWNER} where it lives.")
    out = {"hookEventName": "PreToolUse"}
    if n >= STOP:
        out.update(permissionDecision="deny", permissionDecisionReason=text)
    else:
        out["additionalContext"] = text
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
