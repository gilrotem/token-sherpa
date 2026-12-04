"""What sessions carry before work starts, per project group (main sessions only).

    python startparts.py [--days 7] [--group name=substring ...]

Medians, per group, of the start-up attachments Claude Code records in the transcript: SessionStart hook
output, deferred tool names, skill listing, agent listing, MCP instructions, and the first user message.
Sizes are characters converted to estimated tokens (ASCII ~3.5 chars/token, other scripts ~1.6): approximate.
Attachment type names are those observed in Claude Code transcripts at the time of writing and may change.
Read-only. Stdlib only.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _groups import ROOT, group_of, parse_groups  # noqa: E402

KEYS = ["SessionStart hooks", "deferred tool names", "skill listing", "agent listing", "MCP instructions",
        "first user message"]


def tok(s: str) -> float:
    a = sum(1 for ch in s if ord(ch) < 128)
    return a / 3.5 + (len(s) - a) / 1.6


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--group", action="append", default=[])
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    since = time.time() - a.days * 86400
    groups = parse_groups(a.group)
    parts = collections.defaultdict(lambda: collections.defaultdict(list))
    hooks = collections.defaultdict(collections.Counter)
    for p in glob.glob(os.path.join(ROOT, "*", "*.jsonl")):
        if os.path.getmtime(p) < since:
            continue
        env = group_of(os.path.basename(os.path.dirname(p)), groups)
        if not env:
            continue
        got = collections.defaultdict(float)
        first_user = None
        for i, line in enumerate(open(p, encoding="utf-8", errors="replace")):
            if i > 40:
                break
            try:
                j = json.loads(line)
            except ValueError:
                continue
            att = j.get("attachment")
            if isinstance(att, dict):
                t = att.get("type")
                if t == "hook_success" and att.get("hookEvent") == "SessionStart":
                    c = str(att.get("content") or "")
                    got["SessionStart hooks"] += tok(c)
                    hooks[env][(c.strip().splitlines() or ["(empty)"])[0][:60]] += 1
                elif t == "deferred_tools_delta":
                    got["deferred tool names"] += tok("\n".join(att.get("addedLines") or att.get("addedNames") or []))
                elif t == "skill_listing":
                    got["skill listing"] += tok(str(att.get("content") or ""))
                elif t == "agent_listing_delta":
                    got["agent listing"] += tok(json.dumps(att, ensure_ascii=False))
                elif t == "mcp_instructions_delta":
                    got["MCP instructions"] += tok("\n".join(att.get("addedBlocks") or []))
            elif j.get("type") == "user" and first_user is None:
                c = (j.get("message") or {}).get("content")
                first_user = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        if not got:
            continue
        got["first user message"] = tok(first_user or "")
        for k, v in got.items():
            parts[env][k].append(v)
        parts[env]["_n"].append(1)

    print(f"{'group':24s} {'n':>4s} " + " ".join(f"{k[:14]:>15s}" for k in KEYS))
    for env, d in parts.items():
        print(f"{env[:24]:24s} {len(d['_n']):4d} "
              + " ".join(f"{statistics.median(d[k]) / 1000 if d[k] else 0:14.1f}K" for k in KEYS))
    print("\nSessionStart hook output, first line (count of sessions):")
    for env, c in hooks.items():
        for line, n in c.most_common(4):
            print(f"  {env[:24]:24s} {n:3d}  {line}")


if __name__ == "__main__":
    main()
