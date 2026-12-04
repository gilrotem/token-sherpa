"""PreToolUse hook on Read: append-only logs are never read whole; other big text files get a speed bump.

Why: sessions opened by reading whole logs and state files (a 1.2 MB decision log, its 125 KB index, a
13K-token feed); the result then rides in every later call of the session.
- Append-only logs (by basename: DECISIONS.md, DECISIONS-INDEX.md, CHANGELOG.md, LEDGER.md,
  ROADMAP-ARCHIVE.md, *-LOG.md, *.log, *.jsonl) over LIMIT bytes: a Read without a limit, or with a limit
  over MAX_LINES, is denied every time (no repeat pass), for subagents too.
- Other text files over LIMIT with neither offset nor limit: turned back once per session and path; the
  same Read sent again passes.
- TOKEN_SHERPA_READ_SKIP (comma list of basenames) leaves files to another guard you already run.
Fails open: any error allows the call.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LIMIT = 40_000  # bytes, about 10K tokens of English
MAX_LINES = 400
TEXT = (".md", ".txt", ".jsonl", ".log", ".csv", ".tsv", ".ndjson")
SKIP_NAMES = {x.strip().lower() for x in os.environ.get("TOKEN_SHERPA_READ_SKIP", "").split(",") if x.strip()}


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if data.get("tool_name") != "Read":
        return
    ti = data.get("tool_input") or {}
    path = str(ti.get("file_path") or "")
    if not path:
        return
    name = os.path.basename(path)
    if name.lower() in SKIP_NAMES:
        return
    size = os.path.getsize(path)
    if size <= LIMIT:
        return
    offset, limit = ti.get("offset"), ti.get("limit")
    from routing_lib import is_log_name, log_recipe
    if is_log_name(path):
        try:
            lim = int(limit) if limit is not None else None
        except (TypeError, ValueError):
            lim = None
        # No limit means the default page (2000 lines): too much for a log, with or without offset.
        if lim is None or lim > MAX_LINES:
            deny(log_recipe(name, size))
        return
    if offset is not None or limit is not None or not path.lower().endswith(TEXT):
        return
    from bump_state import first_time
    if not first_time(data.get("session_id") or "", "read", os.path.normcase(os.path.abspath(path))):
        return
    deny(f"{name} is {size // 1024} KB (~{size // 4000}K tokens), and whatever is read stays "
         "in every later call of this session. Read the part you need: Grep for the heading or ID "
         "(-n) and Read with offset/limit, or read its index. If you need the whole file, send the same "
         "Read again and it will pass.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
