"""Start-up cost per project group, from local transcripts (main sessions only).

    python startup.py [--days 7] [--group name=substring ...]

For each group: median context of the first model call (system prompt + tools + instruction files + hooks +
first message), median context at call 10, and which files sessions read in their first 15 calls (how often,
and how big the result was). The gap between call 1 and call 10 is mostly orientation reads.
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
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _groups import ROOT, group_of, parse_groups  # noqa: E402

HOME = os.path.expanduser("~").replace("\\", "/")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--group", action="append", default=[])
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    since = time.time() - a.days * 86400
    groups = parse_groups(a.group)
    stats = collections.defaultdict(lambda: {"first": [], "c10": [], "sessions": 0,
                                             "reads": collections.Counter(), "readsize": collections.Counter()})
    for p in glob.glob(os.path.join(ROOT, "*", "*.jsonl")):
        if os.path.getmtime(p) < since:
            continue
        env = group_of(os.path.basename(os.path.dirname(p)), groups)
        if not env:
            continue
        seen, ctxs, pending, started = set(), [], {}, ""
        for line in open(p, encoding="utf-8", errors="replace"):
            try:
                j = json.loads(line)
            except ValueError:
                continue
            m = j.get("message") or {}
            if j.get("type") == "assistant":
                u = m.get("usage")
                k = (m.get("id"), j.get("requestId"))
                if u and k not in seen:
                    seen.add(k)
                    started = started or j.get("timestamp") or ""
                    if started and datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp() < since:
                        ctxs = []
                        break                                # the session began before the window
                    ctxs.append((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                                + (u.get("cache_read_input_tokens") or 0))
                if len(ctxs) <= 15:
                    for c in m.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Read":
                            pending[c.get("id")] = (c.get("input") or {}).get("file_path", "?")
            elif j.get("type") == "user" and pending and isinstance(m.get("content"), list):
                for c in m["content"]:
                    if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in pending:
                        fp = pending.pop(c["tool_use_id"]).replace("\\", "/").replace(HOME, "~")
                        size = len(json.dumps(c.get("content"), ensure_ascii=False))
                        stats[env]["reads"][fp] += 1
                        stats[env]["readsize"][fp] = max(stats[env]["readsize"][fp], size)
        if len(ctxs) >= 2:
            s = stats[env]
            s["sessions"] += 1
            s["first"].append(ctxs[0])
            if len(ctxs) >= 10:
                s["c10"].append(ctxs[9])

    for env, s in sorted(stats.items(), key=lambda kv: -statistics.median(kv[1]["first"] or [0])):
        f = int(statistics.median(s["first"])) if s["first"] else 0
        c = int(statistics.median(s["c10"])) if s["c10"] else 0
        print(f"\n## {env}: {s['sessions']} sessions | first call median {f / 1000:.0f}K | "
              f"call 10 median {c / 1000:.0f}K")
        for fp, n in s["reads"].most_common(12):
            print(f"   read in {n:3d} sessions  ~{s['readsize'][fp] // 4 / 1000:5.1f}K tok  {fp[-90:]}")


if __name__ == "__main__":
    main()
