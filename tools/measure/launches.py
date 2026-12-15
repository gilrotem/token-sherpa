"""Tally subagent launches by (subagent_type, explicit model) and file-search calls, per project group.

    python launches.py [--days 7] [--group name=substring ...]

Reads Agent tool calls from main-session transcripts. "(inherit)" means no model was passed, so the agent's
own definition or CLAUDE_CODE_SUBAGENT_MODEL decided it. Search calls use the search_streak definition
(routing_lib.tool_is_search). This is the measurement that shows whether read-only work runs on the
expensive tier. A call counts by its own timestamp, once per tool-use id: the file date only skips old files
(before 2026-12-15 a touched file was counted with its whole history). Read-only. Stdlib only.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import sys
import time
from datetime import datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
for _cand in (os.environ.get("TOKEN_SHERPA_HOOKS", ""), os.path.join(_HERE, "..", "..", "hooks"),
              os.path.join(os.path.expanduser("~"), ".claude", "hooks")):
    if _cand and os.path.isfile(os.path.join(_cand, "routing_lib.py")):
        sys.path.insert(0, os.path.abspath(_cand))
        break
from _groups import ROOT, group_of, parse_groups  # noqa: E402
from routing_lib import tool_is_search  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--group", action="append", default=[])
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    since = time.time() - a.days * 86400
    groups = parse_groups(a.group)
    launches = collections.defaultdict(collections.Counter)
    searches = collections.Counter()
    tools = collections.Counter()
    seen = set()
    for p in glob.glob(os.path.join(ROOT, "*", "*.jsonl")):
        if os.path.getmtime(p) < since:
            continue
        env = group_of(os.path.basename(os.path.dirname(p)), groups)
        if not env:
            continue
        cwd = ""
        for line in open(p, encoding="utf-8", errors="replace"):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            cwd = j.get("cwd") or cwd
            m = j.get("message") or {}
            if j.get("type") != "assistant" or not isinstance(m.get("content"), list):
                continue
            try:
                if datetime.fromisoformat((j.get("timestamp") or "").replace("Z", "+00:00")).timestamp() < since:
                    continue
            except ValueError:
                continue
            for b in m["content"]:
                if not isinstance(b, dict) or b.get("type") != "tool_use" or b.get("id") in seen:
                    continue
                seen.add(b.get("id"))
                name, ti = b.get("name") or "", b.get("input") or {}
                tools[env] += 1
                if name in ("Agent", "Task"):
                    kind = str(ti.get("subagent_type") or "general-purpose")
                    launches[env][(kind, str(ti.get("model") or "(inherit)"))] += 1
                else:
                    try:
                        if tool_is_search(name, ti, cwd):
                            searches[env] += 1
                    except Exception:
                        pass
    for env in sorted(tools, key=lambda e: -tools[e]):
        total = sum(launches[env].values())
        print(f"\n## {env}: {tools[env]} tool calls | {searches[env]} searches "
              f"({100 * searches[env] / max(tools[env], 1):.1f}%) | {total} subagent launches")
        for (kind, model), n in launches[env].most_common(15):
            print(f"   {n:5d}  {kind:32s} model={model}")


if __name__ == "__main__":
    main()
