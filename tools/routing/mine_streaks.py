"""Mine search streaks from Claude Code transcripts (token-sherpa routing map). Read-only; never edits MAP.md.

    python mine_streaks.py [--days 14] [--project <substring>] [--map <path to MAP.md>]

Reads ~/.claude/projects/*/*.jsonl modified in the window (main sessions only; */subagents/* skipped). A
streak is >= 3 consecutive search calls (the search_streak hook's definition, routing_lib.tool_is_search)
with no Read/Edit/Write and no owner prompt between them, ending in a Read or Edit. Prints, per project
(most frequent final targets first): the owner's last prompt before the streak, the searches, the file read.
With --map: rows whose target (file, or newest file in a folder) was not modified in 90+ days, and stale
catalogs. Output is markdown.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import time
from collections import defaultdict

# routing_lib lives in the hooks folder: the repo's hooks/ when run from a checkout, else ~/.claude/hooks.
_HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in (os.environ.get("TOKEN_SHERPA_HOOKS", ""), os.path.join(_HERE, "..", "..", "hooks"),
              os.path.join(os.path.expanduser("~"), ".claude", "hooks")):
    if _cand and os.path.isfile(os.path.join(_cand, "routing_lib.py")):
        sys.path.insert(0, os.path.abspath(_cand))
        break
from routing_lib import (find_map, is_placeholder, map_tokens, resolve_token,  # noqa: E402
                         bash_reads_file, tool_is_search)

STALE_DAYS = 90


def prompt_text(msg: dict) -> str | None:
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        texts = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
        return " ".join(texts) if texts else None
    return None


def short(tool: str, ti: dict) -> str:
    if tool in ("Bash", "PowerShell"):
        s = re.sub(r"""^\s*(cd|Set-Location)\s+("[^"]*"|'[^']*'|\S+)\s*(&&|;)\s*""", "",
                   str(ti.get("command") or ""))
    elif tool == "Grep":
        s = f"{ti.get('pattern', '')} in {ti.get('path') or '.'}"
    else:
        s = f"{ti.get('pattern', '')} in {ti.get('path') or '.'}"
    s = " ".join(s.split())
    return f"{tool}: {s[:90]}"


def streaks_in(path: str) -> list[dict]:
    found, run, last_prompt, cwd = [], [], "", ""
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return found
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isSidechain"):
                continue
            cwd = d.get("cwd") or cwd
            t = d.get("type")
            msg = d.get("message") or {}
            if t == "user" and d.get("isMeta"):
                txt = prompt_text(msg) or ""
                if txt.startswith("Another Claude session sent a message"):
                    last_prompt, run = "[from another session] " + re.sub(r"<[^>]+>", " ", txt[38:]), []
                continue
            if t == "user":
                txt = prompt_text(msg)
                if txt is not None and not txt.lstrip().startswith("<"):
                    if txt.startswith("This session is being continued from a previous conversation"):
                        txt = "[resumed after compaction]"
                    last_prompt, run = txt, []
                continue
            if t != "assistant" or not isinstance(msg.get("content"), list):
                continue
            for b in msg["content"]:
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                tool, ti = b.get("name") or "", b.get("input") or {}
                if tool in ("Read", "Edit", "Write"):
                    if len(run) >= 3 and tool in ("Read", "Edit"):
                        found.append({"prompt": last_prompt, "searches": run, "target": ti.get("file_path") or "",
                                      "cwd": cwd})
                    run = []
                elif tool in ("Glob", "Grep", "Bash", "PowerShell"):
                    try:
                        if tool in ("Bash", "PowerShell") and bash_reads_file(str(ti.get("command") or ""), cwd):
                            run = []                       # a shell read ends the streak, as the hook counts it
                        elif tool_is_search(tool, ti, cwd):
                            run.append(short(tool, ti))
                    except Exception:
                        pass
    return found


def newest_mtime(p: str) -> float:
    if os.path.isfile(p):
        return os.path.getmtime(p)
    best = os.path.getmtime(p)
    for i, (root, dirs, files) in enumerate(os.walk(p)):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        for f in files:
            try:
                best = max(best, os.path.getmtime(os.path.join(root, f)))
            except OSError:
                pass
        if i > 2000:
            break
    return best


def map_report(map_arg: str) -> list[str]:
    mp = map_arg if os.path.isfile(map_arg) else find_map(map_arg)
    if not mp:
        return [f"No MAP.md found at {map_arg}"]
    root = os.path.dirname(mp)
    out = [f"## MAP rows not modified in {STALE_DAYS}+ days ({mp})", ""]
    now, n = time.time(), 0
    for tok in dict.fromkeys(map_tokens(mp)):
        if is_placeholder(tok):
            continue
        p = resolve_token(root, tok)
        if not os.path.exists(p):
            out.append(f"- `{tok}`: missing")
            n += 1
            continue
        age = (now - newest_mtime(p)) / 86400
        if age >= STALE_DAYS:
            out.append(f"- `{tok}`: {int(age)} days")
            n += 1
    if not n:
        out.append("- none")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--project", default="")
    ap.add_argument("--map", default="")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    cutoff = time.time() - a.days * 86400
    base = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    by_project: dict[str, list[dict]] = defaultdict(list)
    files = 0
    for fp in glob.glob(os.path.join(base, "*", "*.jsonl")):
        proj = os.path.basename(os.path.dirname(fp))
        if a.project and re.sub(r"[^a-z0-9]", "-", a.project.lower()) not in proj.lower():
            continue
        try:
            if os.path.getmtime(fp) < cutoff:
                continue
        except OSError:
            continue
        files += 1
        by_project[proj].extend(streaks_in(fp))
    total = sum(len(v) for v in by_project.values())
    print(f"# Search streaks (last {a.days} days, {files} main transcripts, {total} streaks)\n")
    for proj, items in sorted(by_project.items(), key=lambda kv: -len(kv[1])):
        if not items:
            continue
        print(f"## {proj} ({len(items)} streaks)\n")
        targets: dict[str, list[dict]] = defaultdict(list)
        for s in items:
            targets[os.path.normpath(s["target"]) if s["target"] else "?"].append(s)
        for target, ss in sorted(targets.items(), key=lambda kv: -len(kv[1])):
            print(f"### {target} ({len(ss)}x)")
            for s in ss:
                pr = " ".join(s["prompt"].split())[:120] or "(no owner prompt before it)"
                print(f"- prompt: \"{pr}\"")
                for q in s["searches"][:8]:
                    print(f"  - {q}")
                if len(s["searches"]) > 8:
                    print(f"  - (+{len(s['searches']) - 8} more)")
            print()
    if a.map:
        print("\n".join(map_report(a.map)))


if __name__ == "__main__":
    main()
