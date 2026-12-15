"""Week-over-week token efficiency of Claude Code at harness level, from local transcripts.

    python weekly.py --a 2026-11-27:2026-12-04 --b 2026-12-04:2026-12-11 [--group name=substr ...]
                     [--json out.json] [--md out.md] [--tz +02:00]
    python weekly.py --weeks 2          # last N complete 7-day windows ending today, latest vs previous

Dates are inclusive start, exclusive end, in the --tz offset (default: local time). A call belongs to a window
by its transcript timestamp; file mtime is only used to skip files older than the earliest window start.
Workload varies a lot from day to day, so every metric is normalised (per call, per session, a share or a
rate) and names the harness lever it reflects. Calls are de-duplicated by (message id, request id);
`<synthetic>` messages are skipped. Cost uses the PRICES table below. Read-only. Stdlib only.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import statistics
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _groups import ROOT, group_of, parse_groups  # noqa: E402

# ---------------------------------------------------------------------------------------------------------
# PRICES: USD per million tokens, per model family (matched as a substring of message.model, in this order).
# >>> PLACEHOLDER VALUES. SET THESE TO YOUR OWN CURRENT PRICES BEFORE TRUSTING ANY COST NUMBER. <<<
# Override without editing: set TOKEN_SHERPA_PRICES_JSON to the path of a JSON file shaped like this dict
# (families present in the file replace the ones here; a partial family dict updates only the keys it has).
# Cache writes: usage.cache_creation splits 5-minute and 1-hour writes (Claude Code writes 1-hour); the 1-hour
# part is priced at "cache_write_1h" (default 2x input), the rest at "cache_write" (5-minute, 1.25x input).
# Families match by substring, longest name first, so "fable-5-1" can be priced apart from "fable".
# The prices file may also be named by PRICES_JSON in the private token-sherpa config (~/.claude/token-sherpa.json).
# ---------------------------------------------------------------------------------------------------------
PRICES = {
    "fable":  {"input": 15.0, "cache_write": 18.75, "cache_read": 1.50, "output": 75.0},   # PLACEHOLDER
    "opus":   {"input": 5.0,  "cache_write": 6.25,  "cache_read": 0.50, "output": 25.0},   # PLACEHOLDER
    "sonnet": {"input": 3.0,  "cache_write": 3.75,  "cache_read": 0.30, "output": 15.0},   # PLACEHOLDER
    "haiku":  {"input": 1.0,  "cache_write": 1.25,  "cache_read": 0.10, "output": 5.0},    # PLACEHOLDER
}
FAMILIES = ["fable", "opus", "sonnet", "haiku"]

DENY_MARKERS = ("hook error:", "permissionDecisionReason", "blocking error")
SEARCH_TOOLS = {"Glob", "Grep"}
SEARCH_WORDS = {"find", "ls", "grep", "rg"}
KINDS = ("all", "main", "sub")


def load_prices() -> dict:
    prices = {k: dict(v) for k, v in PRICES.items()}
    path = prices_path()
    if path:
        with open(path, encoding="utf-8") as f:
            for fam, vals in json.load(f).items():
                if fam.startswith("_") or not isinstance(vals, dict):
                    continue                              # comments such as "_source"
                prices.setdefault(fam, {}).update(vals)
                if fam not in FAMILIES:
                    FAMILIES.append(fam)
    return prices


def prices_path() -> str:
    """TOKEN_SHERPA_PRICES_JSON, else PRICES_JSON in the private config file (via hooks/sherpa_config.py)."""
    p = os.environ.get("TOKEN_SHERPA_PRICES_JSON", "")
    if p:
        return os.path.expanduser(p)
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "hooks"))
        import sherpa_config as cfg
        return os.path.expanduser(cfg._raw("TOKEN_SHERPA_PRICES_JSON"))
    except Exception:
        return ""


def family(model: str) -> str:
    m = (model or "").lower()
    for fam in sorted(FAMILIES, key=len, reverse=True):
        if fam in m:
            return fam
    return "other"


def parse_tz(s: str):
    if not s:
        return None
    m = re.fullmatch(r"([+-])(\d{1,2}):?(\d{2})", s.strip())
    if not m:
        raise SystemExit(f"bad --tz {s!r}; use +02:00")
    off = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return timezone(-off if m.group(1) == "-" else off)


def day_start(d: date, tz) -> datetime:
    naive = datetime(d.year, d.month, d.day)
    return naive.replace(tzinfo=tz) if tz else naive.astimezone()


def parse_window(spec: str, tz) -> tuple[datetime, datetime]:
    try:
        s, e = spec.split(":")
        return day_start(date.fromisoformat(s), tz), day_start(date.fromisoformat(e), tz)
    except ValueError:
        raise SystemExit(f"bad window {spec!r}; use YYYY-MM-DD:YYYY-MM-DD")


def pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    v = sorted(vals)
    return float(v[min(len(v) - 1, int(q * len(v)))])


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def deny_label(text: str) -> str:
    for mk in DENY_MARKERS:
        i = text.find(mk)
        if i >= 0:
            head = text[:i].strip().split(" ")[-1] if i else ""
            event = head.split(":")[0] if head else ""
            tail = re.sub(r"\s+", " ", re.sub(r"\d+", "N", text[i + len(mk):].strip(" :\"{}")))[:40]
            return f"{event} {mk.rstrip(':')}: {tail}".strip()
    return ""


def first_word(cmd: str) -> str:
    cmd = (cmd or "").strip()
    while True:  # skip a leading "cd somewhere &&"
        m = re.match(r"cd\s+(\"[^\"]*\"|'[^']*'|\S+)\s*(&&|;)\s*", cmd)
        if not m:
            break
        cmd = cmd[m.end():]
    w = cmd.split(maxsplit=1)[0] if cmd else ""
    return os.path.basename(w.strip("\"'"))


class Win:
    def __init__(self, label: str, start: datetime, end: datetime):
        self.label, self.start, self.end = label, start, end
        self.calls = []  # (kind, session, subrun, group, fam, inp, cw, cr, out, ctx, cost, day)
        self.compactions = 0
        self.tools = collections.Counter()      # kind -> tool calls
        self.searches = collections.Counter()   # kind -> search calls
        self.launches = collections.Counter()   # (subagent_type, model) -> n
        self.denies = collections.Counter()     # label -> n
        self.retries = 0
        self.first = []                         # call-1 context of main sessions starting in window
        self.c10 = []

    def has(self, t: datetime) -> bool:
        return self.start <= t < self.end


def scan(wins: list[Win], groups, prices, exclude=()) -> dict:
    earliest = min(w.start for w in wins).timestamp()
    seen_calls, seen_tools, seen_results, seen_lines = set(), set(), set(), set()
    files, skipped = 0, 0

    def win_of(ts: str):
        if not ts:
            return None
        try:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
        for w in wins:
            if w.has(t):
                return w
        return None

    for dp, _dn, fn in os.walk(ROOT):
        for f in fn:
            if not f.endswith(".jsonl"):
                continue
            p = os.path.join(dp, f)
            try:
                if os.path.getmtime(p) < earliest:
                    skipped += 1
                    continue
            except OSError:
                continue
            parts = os.path.relpath(p, ROOT).split(os.sep)
            grp = group_of(parts[0], groups)
            if not grp or any(x.lower() in parts[0].lower() for x in exclude):
                continue
            is_sub_file = "subagents" in parts
            session = parts[1] if is_sub_file else f[:-6]
            subrun = f[:-6] if is_sub_file else ""
            files += 1
            file_seen, ctxs = set(), []          # per-file call sequence for start-up context
            names: dict[str, str] = {}           # tool_use id -> name
            pending = None                       # [tool name, remaining, window] after a deny
            boundary_recent = 0
            try:
                fh = open(p, encoding="utf-8", errors="replace")
            except OSError:
                continue
            with fh:
                for line in fh:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    typ = d.get("type")
                    ts = d.get("timestamp") or ""
                    uid = d.get("uuid")
                    # compaction events
                    if typ == "system" and d.get("subtype") == "compact_boundary":
                        boundary_recent = 3
                        if uid not in seen_lines:
                            seen_lines.add(uid)
                            w = win_of(ts)
                            if w:
                                w.compactions += 1
                        continue
                    if d.get("isCompactSummary"):
                        if not boundary_recent and uid not in seen_lines:
                            seen_lines.add(uid)
                            w = win_of(ts)
                            if w:
                                w.compactions += 1
                        boundary_recent = 0
                    elif boundary_recent:
                        boundary_recent -= 1
                    m = d.get("message") or {}
                    content = m.get("content")
                    sidechain = is_sub_file or bool(d.get("isSidechain"))
                    kind = "sub" if sidechain else "main"
                    if typ == "assistant":
                        u = m.get("usage")
                        model = m.get("model", "?")
                        key = (m.get("id"), d.get("requestId"))
                        if u and model != "<synthetic>":
                            inp = u.get("input_tokens") or 0
                            cw = u.get("cache_creation_input_tokens") or 0
                            cw1h = min(cw, ((u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0))
                            cr = u.get("cache_read_input_tokens") or 0
                            out = u.get("output_tokens") or 0
                            ctx = inp + cw + cr
                            if key not in file_seen:
                                file_seen.add(key)
                                ctxs.append((ctx, ts))
                            if key not in seen_calls and ts:
                                seen_calls.add(key)
                                w = win_of(ts)
                                if w:
                                    fam = family(model)
                                    pr = prices.get(fam, {})
                                    cw1h_rate = pr.get("cache_write_1h", 2 * pr.get("input", 0))
                                    cost = (inp * pr.get("input", 0) + (cw - cw1h) * pr.get("cache_write", 0)
                                            + cw1h * cw1h_rate
                                            + cr * pr.get("cache_read", 0) + out * pr.get("output", 0)) / 1e6
                                    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                                    day = t.astimezone(w.start.tzinfo).date().isoformat()
                                    w.calls.append((kind, session, subrun, grp, fam, inp, cw, cr, out, ctx,
                                                    cost, day))
                        if isinstance(content, list):
                            for b in content:
                                if not isinstance(b, dict) or b.get("type") != "tool_use":
                                    continue
                                tid, name, ti = b.get("id"), b.get("name") or "", b.get("input") or {}
                                names[tid] = name
                                if pending:
                                    if name == pending[0]:
                                        pending[2].retries += 1
                                        pending = None
                                    else:
                                        pending[1] -= 1
                                        if pending[1] <= 0:
                                            pending = None
                                if tid in seen_tools:
                                    continue
                                seen_tools.add(tid)
                                w = win_of(ts)
                                if not w:
                                    continue
                                w.tools[kind] += 1
                                if name in SEARCH_TOOLS or (name in ("Bash", "PowerShell") and isinstance(ti, dict)
                                                            and first_word(str(ti.get("command", "")))
                                                            in SEARCH_WORDS):
                                    w.searches[kind] += 1
                                if name in ("Agent", "Task") and kind == "main" and isinstance(ti, dict):
                                    w.launches[(str(ti.get("subagent_type") or "general-purpose"),
                                                str(ti.get("model") or "(inherit)"))] += 1
                    elif typ == "user" and isinstance(content, list):
                        for c in content:
                            if not isinstance(c, dict) or c.get("type") != "tool_result" or not c.get("is_error"):
                                continue
                            txt = text_of(c.get("content"))
                            if not any(mk in txt for mk in DENY_MARKERS):
                                continue
                            tid = c.get("tool_use_id")
                            if tid in seen_results:
                                continue
                            seen_results.add(tid)
                            w = win_of(ts)
                            if not w:
                                continue
                            w.denies[deny_label(txt)] += 1
                            if tid in names:
                                pending = [names[tid], 3, w]
            if not is_sub_file and len(ctxs) >= 2:
                w = win_of(ctxs[0][1])
                if w:
                    w.first.append(ctxs[0][0])
                    if len(ctxs) >= 10:
                        w.c10.append(ctxs[9][0])
    return {"files_scanned": files, "files_skipped_by_mtime": skipped}


def metrics(w: Win) -> dict:
    r: dict = {"label": w.label, "start": w.start.isoformat(), "end": w.end.isoformat()}
    by = {k: [c for c in w.calls if k == "all" or c[0] == k] for k in KINDS}
    for k in KINDS:
        cs = by[k]
        n = len(cs)
        ctx = [c[9] for c in cs]
        sess = {c[1] for c in cs} if k != "sub" else {(c[1], c[2]) for c in cs}
        cost = sum(c[10] for c in cs)
        sum_ctx = sum(ctx)
        r[k] = {
            "calls": n, "sessions": len(sess), "active_days": len({c[11] for c in cs}),
            "input_mean": sum(c[5] for c in cs) / n if n else 0,
            "cache_write_mean": sum(c[6] for c in cs) / n if n else 0,
            "cache_read_mean": sum(c[7] for c in cs) / n if n else 0,
            "output_mean": sum(c[8] for c in cs) / n if n else 0,
            "ctx_mean": sum_ctx / n if n else 0,
            "ctx_median": statistics.median(ctx) if ctx else 0,
            "ctx_p90": pct(ctx, 0.9),
            "ctx_total": sum_ctx,
            "cache_hit": sum(c[7] for c in cs) / sum_ctx if sum_ctx else 0,
            "cost_total": cost,
            "cost_per_call": cost / n if n else 0,
            "cost_per_session": cost / len(sess) if sess else 0,
            "long_150k": sum(1 for x in ctx if x > 150_000) / n if n else 0,
            "long_300k": sum(1 for x in ctx if x > 300_000) / n if n else 0,
            "tool_calls": w.tools["main"] + w.tools["sub"] if k == "all" else w.tools[k],
        }
        tc = r[k]["tool_calls"]
        sc = w.searches["main"] + w.searches["sub"] if k == "all" else w.searches[k]
        r[k]["search_share"] = sc / tc if tc else 0
        fams = collections.defaultdict(lambda: [0, 0.0])
        for c in cs:
            fams[c[4]][0] += 1
            fams[c[4]][1] += c[10]
        r[k]["routing"] = {f: {"call_share": v[0] / n if n else 0, "cost_share": v[1] / cost if cost else 0}
                           for f, v in fams.items()}
    a, s = r["all"], r["sub"]
    main_sessions = r["main"]["sessions"]
    launches = sum(w.launches.values())
    r["subagent"] = {
        "call_share": s["calls"] / a["calls"] if a["calls"] else 0,
        "ctx_share": s["ctx_total"] / a["ctx_total"] if a["ctx_total"] else 0,
        "launches": launches,
        "launches_per_session": launches / main_sessions if main_sessions else 0,
        "by_type_model": {f"{t} | {m}": n for (t, m), n in w.launches.most_common()},
    }
    r["compaction"] = {"events": w.compactions,
                       "per_100_sessions": 100 * w.compactions / a["sessions"] if a["sessions"] else 0}
    denies = sum(w.denies.values())
    r["hooks"] = {"denies": denies, "denies_per_1k_tool_calls": 1000 * denies / a["tool_calls"] if a["tool_calls"] else 0,
                  "retries_after_deny": w.retries,
                  "retry_share": w.retries / denies if denies else 0,
                  "by_reason": dict(w.denies.most_common())}
    r["startup"] = {"sessions": len(w.first),
                    "call1_median": statistics.median(w.first) if w.first else 0,
                    "call10_median": statistics.median(w.c10) if w.c10 else 0}
    # heavy hitters
    total = a["cost_total"]
    sess = collections.defaultdict(list)
    grp = collections.defaultdict(list)
    for c in w.calls:
        sess[(c[1], c[3])].append(c)
        grp[c[3]].append(c)

    def top(d, keyfn):
        rows = []
        for k, cs in sorted(d.items(), key=lambda kv: -sum(c[10] for c in kv[1]))[:10]:
            cost = sum(c[10] for c in cs)
            rows.append({"name": keyfn(k), "cost": cost, "calls": len(cs),
                         "ctx_p90": pct([c[9] for c in cs], 0.9), "share": cost / total if total else 0})
        return rows
    r["top_sessions"] = top(sess, lambda k: f"{k[0][:8]} ({k[1]})")
    r["top_groups"] = top(grp, lambda k: k)
    return r


# ---------------------------------------------------------------------------------------------------------
def fmt(v, kind: str) -> str:
    if kind == "n":
        return f"{v:,.0f}"
    if kind == "k":
        return f"{v / 1000:,.1f}K"
    if kind == "p":
        return f"{100 * v:.1f}%"
    if kind == "$":
        return f"${v:,.2f}" if v >= 1 else f"${v:.4f}"
    if kind == "f":
        return f"{v:.2f}"
    return str(v)


def delta(a, b, kind: str) -> str:
    if kind == "p":
        return f"{100 * (b - a):+.1f}pp"
    if not a:
        return "n/a"
    return f"{100 * (b - a) / a:+.0f}%"


def render(ms: list[dict], meta: dict) -> str:
    labels = [m["label"] for m in ms]
    head = "| Metric | " + " | ".join(labels) + " | Δ | Lever |"
    sep = "|---|" + "---|" * len(labels) + "---|---|"
    out = [f"# Claude Code weekly efficiency",
           "",
           " | ".join(f"{m['label']}: {m['start'][:10]} to {m['end'][:10]} (excl.)" for m in ms)
           + f" | files scanned {meta['files_scanned']} | Δ = {labels[-1]} vs {labels[-2]}"
           + (" | prices: PLACEHOLDER" if meta.get("placeholder_prices") else ""),
           ""]

    def table(title: str, rows: list[tuple]) -> None:
        out.extend([f"## {title}", "", head, sep])
        for name, getter, kind, lever in rows:
            vals = [getter(m) for m in ms]
            out.append(f"| {name} | " + " | ".join(fmt(v, kind) for v in vals)
                       + f" | {delta(vals[-2], vals[-1], kind)} | {lever} |")
        out.append("")

    def per_kind(name, key, kind, lever, kinds=KINDS):
        return [(f"{name} ({k})", (lambda m, k=k: m[k][key]), kind, lever) for k in kinds]

    table("1. Volume", per_kind("calls", "calls", "n", "workload (context only)")
          + per_kind("sessions", "sessions", "n", "workload (sub = subagent runs)")
          + [("active days", lambda m: m["all"]["active_days"], "n", "workload"),
             ("calls per active day", lambda m: m["all"]["calls"] / max(m["all"]["active_days"], 1), "n",
              "workload intensity"),
             ("calls per session (main)", lambda m: m["main"]["calls"] / max(m["main"]["sessions"], 1), "f",
              "fewer turns per task")])
    rows = []
    for key, nm, kind, lever in (("input_mean", "input / call", "n", "uncached tail"),
                                 ("cache_write_mean", "cache write / call", "k", "cache busting, idle gaps"),
                                 ("cache_read_mean", "cache read / call", "k", "context riding each call"),
                                 ("output_mean", "output / call", "k", "verbosity")):
        rows += per_kind(nm, key, kind, lever, ("main", "sub"))
    table("2. Tokens per call (mean)", rows)
    table("3. Context per call", per_kind("mean", "ctx_mean", "k", "fixed load + orientation reads")
          + per_kind("median", "ctx_median", "k", "fixed load + orientation reads")
          + per_kind("p90", "ctx_p90", "k", "long sessions, big reads"))
    table("4. Cache hit ratio", per_kind("cache_read / context", "cache_hit", "p", "idle gaps, cache busting"))
    table("5. Cost (price-weighted)", per_kind("per call", "cost_per_call", "$", "context x model tier")
          + per_kind("per session", "cost_per_session", "$", "calls x context x tier")
          + [("total", lambda m: m["all"]["cost_total"], "$", "workload (context only)")])
    fams = sorted({f for m in ms for k in ("main", "sub") for f in m[k]["routing"]},
                  key=lambda f: FAMILIES.index(f) if f in FAMILIES else 99)
    rows = []
    for k in ("main", "sub"):
        for f in fams:
            rows.append((f"{k} {f}: % calls", lambda m, k=k, f=f: m[k]["routing"].get(f, {}).get("call_share", 0),
                         "p", "routing rule (tier per kind of work)"))
            rows.append((f"{k} {f}: % cost", lambda m, k=k, f=f: m[k]["routing"].get(f, {}).get("cost_share", 0),
                         "p", "routing rule (tier per kind of work)"))
    table("6. Model routing share", rows)
    table("7. Subagents", [
        ("% of calls in subagents", lambda m: m["subagent"]["call_share"], "p", "delegation volume"),
        ("% of context tokens in subagents", lambda m: m["subagent"]["ctx_share"], "p", "fixed load per subagent"),
        ("launches per main session", lambda m: m["subagent"]["launches_per_session"], "f", "delegation rule"),
    ])
    combos = collections.Counter()
    for m in ms:
        for k, n in m["subagent"]["by_type_model"].items():
            combos[k] += n
    if combos:
        table("7b. Launches by subagent_type | explicit model (share of launches)",
              [(k, lambda m, k=k: m["subagent"]["by_type_model"].get(k, 0) / max(m["subagent"]["launches"], 1),
                "p", "routing rule (explicit model)") for k, _ in combos.most_common(12)])
    table("8. Compaction", [
        ("compact events", lambda m: m["compaction"]["events"], "n", "session length"),
        ("per 100 sessions", lambda m: m["compaction"]["per_100_sessions"], "f", "session length, big reads"),
    ])
    reasons = collections.Counter()
    for m in ms:
        reasons.update(m["hooks"]["by_reason"])
    table("9. Hook denials", [
        ("denies per 1K tool calls", lambda m: m["hooks"]["denies_per_1k_tool_calls"], "f", "guard strictness"),
        ("retries after deny (same tool in next 3)", lambda m: m["hooks"]["retry_share"], "p",
         "guard false positives"),
    ] + [(f"`{r}`", lambda m, r=r: m["hooks"]["by_reason"].get(r, 0), "n", "guard false positives")
         for r, _ in reasons.most_common(10)])
    table("10. Searches", per_kind("% of tool calls that search", "search_share", "p", "MAP.md, search guard"))
    table("11. Start-up context (main sessions)", [
        ("sessions measured", lambda m: m["startup"]["sessions"], "n", "workload"),
        ("call 1 median", lambda m: m["startup"]["call1_median"], "k", "fixed load"),
        ("call 10 median", lambda m: m["startup"]["call10_median"], "k", "fixed load + orientation reads"),
    ])
    table("13. Long-context calls", per_kind("% > 150K", "long_150k", "p", "session length, compaction")
          + per_kind("% > 300K", "long_300k", "p", "session length, compaction"))
    last = ms[-1]
    for title, key in (("12a. Top sessions by cost", "top_sessions"), ("12b. Top project groups by cost", "top_groups")):
        out.extend([f"## {title} ({last['label']})", "", "| Name | Cost | Calls | Context p90 | Share |",
                    "|---|---|---|---|---|"])
        for row in last[key]:
            out.append(f"| {row['name']} | {fmt(row['cost'], '$')} | {row['calls']:,} | {fmt(row['ctx_p90'], 'k')} "
                       f"| {fmt(row['share'], 'p')} |")
        out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--a", default="", help="window A, YYYY-MM-DD:YYYY-MM-DD (end exclusive)")
    ap.add_argument("--b", default="", help="window B, YYYY-MM-DD:YYYY-MM-DD (end exclusive)")
    ap.add_argument("--weeks", type=int, default=0, help="last N complete 7-day windows ending today")
    ap.add_argument("--group", action="append", default=[])
    ap.add_argument("--exclude", action="append", default=[], help="skip transcript folders whose name contains "
                    "this (repeatable), e.g. transcripts copied in from another computer")
    ap.add_argument("--tz", default="", help="UTC offset such as +02:00 (default: local time)")
    ap.add_argument("--json", default="")
    ap.add_argument("--md", default="")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    tz = parse_tz(a.tz)
    if a.weeks:
        if a.weeks < 2:
            raise SystemExit("--weeks needs 2 or more")
        today = datetime.now(tz).date() if tz else date.today()
        wins = []
        for i in range(a.weeks, 0, -1):
            e = today - timedelta(days=7 * (i - 1))
            s = e - timedelta(days=7)
            wins.append(Win(f"W-{i}" if i > 1 else "W0", day_start(s, tz), day_start(e, tz)))
    elif a.a and a.b:
        wins = [Win("A", *parse_window(a.a, tz)), Win("B", *parse_window(a.b, tz))]
    else:
        raise SystemExit("give --a and --b, or --weeks N")
    prices = load_prices()
    meta = scan(wins, parse_groups(a.group), prices, [x for x in a.exclude if x])
    meta["exclude"] = a.exclude
    meta["placeholder_prices"] = not prices_path()
    meta["prices"] = prices
    ms = [metrics(w) for w in wins]
    md = render(ms, meta)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(md + "\n")
    else:
        print(md)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "windows": ms}, f, indent=1, default=str)


if __name__ == "__main__":
    main()
