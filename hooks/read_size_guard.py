"""PreToolUse hook on Read: append-only logs are never read whole.

Why: sessions opened by reading whole logs (a 1.2 MB decision log, its 125 KB index); the result then rides
in every later call of the session.
- Append-only logs (by basename: DECISIONS.md, DECISIONS-INDEX.md, CHANGELOG.md, LEDGER.md,
  ROADMAP-ARCHIVE.md, *-LOG.md, *.log, *.jsonl) over LIMIT bytes: a Read without a limit, or with a limit
  over MAX_LINES, is denied every time (no repeat pass), for subagents too.
- Every other file passes, whatever its size.
- READ_SKIP (sherpa_config: basenames) leaves files to another guard you already run; with READ_SKIP_PLUGIN
  set, only in projects where that plugin is enabled.
Fails open: any error allows the call.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402

LIMIT = 200_000  # bytes, about 50K tokens of English
MAX_LINES = 400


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
    if name.lower() in cfg.READ_SKIP and (not cfg.READ_SKIP_PLUGIN
                                          or cfg.plugin_enabled_above(path, cfg.READ_SKIP_PLUGIN)):
        return
    size = os.path.getsize(path)
    if size <= LIMIT:
        return
    limit = ti.get("limit")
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


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
