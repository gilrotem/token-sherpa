"""Token usage from local Claude Code transcripts: by day x model, main vs subagent, per project, per session,
and a histogram of context size per call.

    python usage.py [--days 7] [--json by_session.json]

Reads ~/.claude/projects/**/*.jsonl modified in the window. Every assistant message carries a usage block;
calls are de-duplicated by (message id, request id). Columns: input | cache_write | cache_read | output | calls.
Read-only. Stdlib only.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.expanduser(os.path.join("~", ".claude", "projects"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", default="", help="also write per-session totals to this JSON file")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    since = datetime.now(timezone.utc) - timedelta(days=a.days)
    since_ts = since.timestamp()

    seen = set()
    new = lambda: [0, 0, 0, 0, 0]  # noqa: E731
    by_day_model = collections.defaultdict(new)
    by_proj_model = collections.defaultdict(new)
    by_session = collections.defaultdict(new)
    sidechain = collections.defaultdict(new)
    ctx_hist = collections.Counter()

    files = []
    for dp, _dn, fn in os.walk(ROOT):
        for f in fn:
            if f.endswith(".jsonl"):
                p = os.path.join(dp, f)
                try:
                    if os.path.getmtime(p) >= since_ts:
                        files.append(p)
                except OSError:
                    pass

    for p in files:
        rel = os.path.relpath(p, ROOT)
        proj = rel.split(os.sep)[0]
        is_sub = "subagents" in rel
        try:
            fh = open(p, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                m = d.get("message") or {}
                u = m.get("usage")
                if not u or d.get("type") != "assistant" or not d.get("timestamp"):
                    continue
                t = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
                if t < since:
                    continue
                key = (m.get("id"), d.get("requestId"))
                if key in seen:
                    continue
                seen.add(key)
                model = m.get("model", "?")
                if model == "<synthetic>":
                    continue
                vals = [u.get("input_tokens", 0) or 0, u.get("cache_creation_input_tokens", 0) or 0,
                        u.get("cache_read_input_tokens", 0) or 0, u.get("output_tokens", 0) or 0, 1]
                ctx = vals[0] + vals[1] + vals[2]
                ctx_hist[min(ctx // 50000, 8) * 50] += 1
                day = t.astimezone().strftime("%m-%d")
                sid = d.get("sessionId", "?")
                kind = "sub" if (is_sub or d.get("isSidechain")) else "main"
                for agg, k in ((by_day_model, (day, model)), (by_proj_model, (proj, model)),
                               (by_session, (sid, model, kind)), (sidechain, (kind, model))):
                    for i in range(5):
                        agg[k][i] += vals[i]

    def fmt(n: int) -> str:
        return f"{n / 1e6:8.1f}M"

    def show(title: str, agg: dict, top: int | None = None) -> None:
        print(f"\n== {title} ==  (input | cache_write | cache_read | output | calls)")
        items = sorted(agg.items(), key=lambda kv: -(kv[1][0] + kv[1][1] + kv[1][2]))
        for k, v in items[:top]:
            print(f"{str(k)[:95]:95s} {fmt(v[0])} {fmt(v[1])} {fmt(v[2])} {fmt(v[3])} {v[4]:7d}")

    print(f"last {a.days} days | files scanned: {len(files)} | unique calls: {len(seen)}")
    show("by day x model", dict(sorted(by_day_model.items())))
    show("main vs subagent x model", sidechain)
    show("by project x model (top 25)", by_proj_model, 25)
    show("by session (top 30)", by_session, 30)
    print("\n== context size per call (K tokens bucket -> calls) ==")
    for k in sorted(ctx_hist):
        print(f"{k:4d}K+ {ctx_hist[k]}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({str(k): v for k, v in by_session.items()}, f)


if __name__ == "__main__":
    main()
