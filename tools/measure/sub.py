"""Per-subagent breakdown of one or more sessions: total context tokens read, calls, average and peak context,
model, and the first line of the brief.

    python sub.py <session-folder> [<session-folder> ...]

A session folder is ~/.claude/projects/<project>/<session-id>/ (the one holding subagents/*.jsonl).
Read-only. Stdlib only.
"""
import glob
import json
import os
import sys


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    for d in sys.argv[1:]:
        rows = []
        for p in glob.glob(os.path.join(d, "subagents", "*.jsonl")):
            seen, calls, read, peak, first, model = set(), 0, 0, 0, None, None
            for line in open(p, encoding="utf-8", errors="replace"):
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if first is None and j.get("type") == "user":
                    c = (j.get("message") or {}).get("content")
                    first = (c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))[:110].replace("\n", " ")
                u = (j.get("message") or {}).get("usage")
                if j.get("type") != "assistant" or not u:
                    continue
                k = (j["message"].get("id"), j.get("requestId"))
                if k in seen:
                    continue
                seen.add(k)
                calls += 1
                model = j["message"].get("model")
                ctx = ((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                       + (u.get("cache_read_input_tokens") or 0))
                read += ctx
                peak = max(peak, ctx)
            rows.append((read, calls, peak, model, first))
        rows.sort(reverse=True, key=lambda r: r[0])
        total = sum(r[0] for r in rows)
        print(f"\n### {os.path.basename(os.path.normpath(d))} subagents={len(rows)} total_ctx_tokens={total / 1e6:.0f}M")
        for read, calls, peak, model, first in rows[:12]:
            print(f"{read / 1e6:6.0f}M calls={calls:4d} avg={read / max(calls, 1) / 1e3:4.0f}K "
                  f"max={peak / 1e3:4.0f}K {model} | {first}")


if __name__ == "__main__":
    main()
