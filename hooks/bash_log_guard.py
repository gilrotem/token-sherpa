"""PreToolUse hook on Bash|PowerShell: an append-only log over 40 KB is read only by narrow reads.

The shell half of read_size_guard. When a command names a protected log
(routing_lib.is_log_name: DECISIONS.md, DECISIONS-INDEX.md, CHANGELOG.md, LEDGER.md, ROADMAP-ARCHIVE.md,
*-LOG.md, *.log, *.jsonl) that exists (relative to cwd) and is over 40 KB, the segment that names it must
be a narrow read: grep/rg/Select-String/findstr with a non-empty pattern, or with -c/-l/-L/-q (counts and
names only); sed -n with ranges totalling <= 400 lines ('A,Bp', 'A,+Np', several ranges joined by ';',
'/re/p'; a range built from shell expansion such as "${n},$((n+25))p" counts its literal +N, and an
address it cannot size passes), or sed -i; head/tail -n N with N <= 400; Get-Content/gc with -TotalCount/
-Head/-First/-Tail/-Last <= 400. A whole read (cat, type, more, less, awk, nl, tac, bat, sed without -n,
Get-Content without a cap) is denied with the grep -n / offset recipe, unless its pipeline is narrowed by
a later grep/head/tail/Select-Object -First/-Last/wc. A script interpreter (python, node, ...) naming the
file passes: it filters, and its output size is unknown; only inline code that prints the whole file
(print(open(f).read()), console.log(readFileSync(f))) is denied. Appends (>>, >), git, ls, stat, cp, mv and
anything unrecognised pass: when unsure, allow. Applies to subagents too. Fails open.
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from routing_lib import (LOG_LIMIT, LOG_MAX_LINES, first_word, is_log_name, log_recipe,  # noqa: E402
                         resolve_arg, split_segments, words)

SEARCHERS = {"grep", "egrep", "fgrep", "rg", "select-string", "sls", "findstr"}
WHOLE_READERS = {"cat", "type", "more", "less", "awk", "gawk", "nl", "tac", "bat", "get-content", "gc",
                 "od", "xxd", "strings"}
INTERPRETERS = {"python", "python3", "py", "node", "deno", "bun", "perl", "ruby"}
DUMPS = re.compile(r"print\(\s*open\([^()]*\)\.read\(\)\s*\)|console\.log\(\s*(?:fs\.)?readFileSync\(")
COUNT_FLAGS = {"-c", "--count", "-l", "--files-with-matches", "-L", "--files-without-match", "-q", "--quiet"}
CAND = re.compile(r"[^\s'\"<>|;&()=,]+")


def num(s: str):
    try:
        return int(str(s).lstrip("+"))
    except (TypeError, ValueError):
        return None


def grep_ok(ws: list[str]) -> bool:
    """A grep-like call with a non-empty pattern, or one that prints only counts or file names."""
    if any(w in COUNT_FLAGS or re.fullmatch(r"-[A-Za-z]*[clLq][A-Za-z]*", w) for w in ws[1:]):
        return True
    i, pattern = 1, None
    while i < len(ws):
        w = ws[i]
        if w in ("-e", "--regexp", "-pattern", "-Pattern") and i + 1 < len(ws):
            pattern = ws[i + 1]
            break
        if w.startswith("--regexp="):
            pattern = w.split("=", 1)[1]
            break
        if w.startswith("-") or w.startswith("/"):
            i += 1
            continue
        pattern = w
        break
    return bool(pattern and pattern.strip() not in ("", "^", "$", ".*", ".", "^.*$"))


def lines_ok(ws: list[str]) -> bool:
    """head/tail: default 10 lines passes; -n N / -N / --lines=N must be <= 400; tail -n +N fails."""
    for i, w in enumerate(ws[1:], 1):
        val = None
        if w in ("-n", "--lines") and i + 1 < len(ws):
            val = ws[i + 1]
        elif w.startswith("--lines="):
            val = w.split("=", 1)[1]
        elif re.fullmatch(r"-n\+?\d+", w):
            val = w[2:]
        elif re.fullmatch(r"-\d+", w):
            val = w[1:]
        if val is not None:
            if val.startswith("+"):
                return False
            n = num(val)
            return n is not None and n <= LOG_MAX_LINES
    return True


def sed_ok(ws: list[str]) -> bool:
    if any(w == "-i" or w.startswith("-i") or w == "--in-place" for w in ws[1:]):
        return True                                       # an edit, not a read
    if not any(w in ("-n", "--quiet", "--silent") or re.fullmatch(r"-n\w*", w) for w in ws[1:]):
        return False
    scripts = [w for w in ws[1:] if not w.startswith("-")]
    if not scripts:
        return False
    return script_lines(scripts[0]) is not None


def script_lines(sc: str) -> int | None:
    """Lines a sed -n print script can emit, or None when it may print the whole file.

    Each ';'-separated command must be a print: 'Ap', 'A,Bp', 'A,+Np', '/re/p', '/re/,+Np'. Shell expansion
    in an address ("${n},$((n+25))p", "$(grep ...),+25p") uses its literal +N; an address it cannot size
    passes (when unsure, allow). Total over LOG_MAX_LINES is None."""
    total = 0
    for part in [p.strip() for p in re.split(r";(?![^(]*\))", sc.strip()) if p.strip()]:
        if not part.endswith("p"):
            return None
        body = part[:-1].strip()
        if body == "$" or re.fullmatch(r"/.+/", body):
            total += 1                                     # a search: matching lines only
            continue
        m = re.fullmatch(r"(\d+)\s*(?:,\s*(\d+))?", body)
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            if b < a:
                return None
            total += b - a + 1
            continue
        m = re.fullmatch(r"(?:\d+|/.+/|\$.+)\s*,\s*(?:\+\s*(\d+)|\$\(\(\s*\w+\s*\+\s*(\d+)\s*\)\))", body)
        if m:
            total += int(m.group(1) or m.group(2)) + 1
            continue
        if "$" in body and not body.rstrip().endswith("$"):
            continue                                       # shell-computed address: cannot size it, allow
        return None
    return total if total <= LOG_MAX_LINES + 1 else None


def gc_ok(ws: list[str]) -> bool:
    for i, w in enumerate(ws):
        lw = w.lower()
        if lw in ("-totalcount", "-head", "-first", "-tail", "-last") and i + 1 < len(ws):
            n = num(ws[i + 1])
            return n is not None and n <= LOG_MAX_LINES
    return False


def narrows(seg: str) -> bool:
    ws = words(seg)
    fw = first_word(ws)
    if fw in SEARCHERS:
        return grep_ok(ws)
    if fw in ("head", "tail"):
        return lines_ok(ws)
    if fw in ("wc", "measure-object", "jq"):
        return fw != "jq"
    if fw in ("select-object", "select"):
        return gc_ok(ws)
    if fw == "sed":
        return sed_ok(ws) and not any(w.startswith("-i") for w in ws[1:])
    return False


def segment_ok(seg: str, rest: list[str]) -> bool:
    ws = words(seg)
    fw = first_word(ws)
    if fw in SEARCHERS:
        return grep_ok(ws)
    if fw in ("head", "tail"):
        return lines_ok(ws)
    if fw == "sed":
        return sed_ok(ws) or any(narrows(r) for r in rest)
    if fw in ("get-content", "gc", "cat", "type") and gc_ok(ws):
        return True
    if fw in WHOLE_READERS:
        return any(narrows(r) for r in rest)
    if fw in INTERPRETERS:
        return not DUMPS.search(seg) or any(narrows(r) for r in rest)
    return True                                            # git, ls, stat, cp, echo, unknown: allow


def protected_in(seg: str, cwd: str) -> tuple[str, int] | None:
    """The first protected log over the limit this segment reads (append targets excluded)."""
    for m in CAND.finditer(seg):
        tok = m.group(0)
        if not is_log_name(tok):
            continue
        before = seg[:m.start()].rstrip(" '\"")
        if before.endswith(">"):
            continue                                       # >> log or > log: a write
        p = resolve_arg(cwd, tok)
        try:
            size = os.path.getsize(p)
        except OSError:
            continue
        if size > LOG_LIMIT:
            return os.path.basename(p), size
    return None


def decide(data: dict) -> str | None:
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return None
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    cwd = data.get("cwd") or os.getcwd()
    for pipe in split_segments(cmd):
        for i, seg in enumerate(pipe):
            hit = protected_in(seg, cwd)
            if hit and not segment_ok(seg, pipe[i + 1:]):
                return log_recipe(*hit)
    return None


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    reason = decide(data)
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
