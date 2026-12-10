"""Shared helpers for the token-sherpa hooks and tools (MAP.md resolution and parsing, protected logs,
search-command detection, session context size). Imported by spawn_model_guard, read_size_guard, bash_log_guard, check_map,
search_streak, map_register and tools/routing/*. Stdlib only; every caller fails open."""
from __future__ import annotations

import glob
import json
import os
import re
import shlex

HOME = os.path.normcase(os.path.abspath(os.path.expanduser("~")))
LOG_NAMES = {"decisions.md", "decisions-index.md", "changelog.md", "ledger.md", "roadmap-archive.md"}
LOG_LIMIT = 40_000          # bytes
LOG_MAX_LINES = 400
MAP_CAP = 8_192             # MAP.md + MAP.local.md, bytes
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".svg")
CODE_TREES = ("src", "app", "components", "lib", "node_modules")
SEARCH_CMDS = {"find", "ls", "dir", "tree", "rg", "grep", "get-childitem", "gci", "select-string"}
# Shell commands that read a named file into the conversation: a read, as the Read tool is.
READ_CMDS = {"cat", "type", "head", "tail", "sed", "less", "more", "bat", "nl", "get-content", "gc", "diff",
             "cmp", "jq", "grep", "rg", "select-string"}


def read_stdin() -> dict:
    """Hook payload from stdin, decoded as UTF-8 on every platform (Windows consoles default to cp125x)."""
    import sys
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    return data if isinstance(data, dict) else {}


# ---------- session context ----------

def context_tokens(transcript_path: str, tail_bytes: int = 4 * 1024 * 1024, need: str = "") -> int | None:
    """Context size of the session's latest main-thread call: input + cache write + cache read of the last
    assistant message with a usage block (subagent lines skipped). None when it cannot be read.
    need: return only from a line containing this text (a tool_use id), else None."""
    try:
        with open(transcript_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail_bytes))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return None
    for line in reversed(lines):
        if '"usage"' not in line or '"assistant"' not in line or (need and need not in line):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        u = (d.get("message") or {}).get("usage") or {}
        if not u:
            continue
        return int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) +             int(u.get("cache_read_input_tokens") or 0)
    return None


def call_context(transcript_path: str, tool_use_id: str = "", wait: float = 3.0) -> int | None:
    """Context of the call that made this tool request. PreToolUse can fire before Claude Code writes that
    call's assistant line (always so on a session's first call), so wait up to `wait` seconds for the line
    carrying tool_use_id; then fall back to the latest main-thread usage."""
    import time
    if tool_use_id:
        end = time.time() + wait
        while True:
            ctx = context_tokens(transcript_path, need=tool_use_id)
            if ctx is not None or time.time() >= end:
                break
            time.sleep(0.15)
        if ctx is not None:
            return ctx
    return context_tokens(transcript_path)

# ---------- protected logs ----------

def is_log_name(path: str) -> bool:
    name = os.path.basename(str(path).rstrip("/\\")).lower()
    return (name in LOG_NAMES or name.endswith("-log.md") or name.endswith(".log")
            or name.endswith(".jsonl"))


def log_recipe(name: str, size: int) -> str:
    return (f"{name} is an append-only log ({size // 1024} KB) and is never read whole. "
            f"grep -n for the ID or heading first, then Read with offset and a limit up to {LOG_MAX_LINES} lines "
            f"(or sed -n 'A,Bp' / head / tail -n with at most {LOG_MAX_LINES} lines).")


# ---------- MAP.md ----------

def find_map(start: str) -> str | None:
    """Walk up from start looking for MAP.md; stop (without crossing) at a folder holding .git or _template,
    or at the home folder."""
    try:
        d = os.path.abspath(start or os.getcwd())
    except Exception:
        return None
    if os.path.isfile(d):
        d = os.path.dirname(d)
    for _ in range(40):
        cand = os.path.join(d, "MAP.md")
        if os.path.isfile(cand):
            return cand
        if (os.path.exists(os.path.join(d, ".git")) or os.path.isdir(os.path.join(d, "_template"))
                or os.path.normcase(d) == HOME):
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent
    return None


def map_files(map_path: str) -> list[str]:
    files = [map_path]
    local = os.path.join(os.path.dirname(map_path), "MAP.local.md")
    if os.path.isfile(local):
        files.append(local)
    return files


def map_tokens(map_path: str) -> list[str]:
    """Backticked tokens in the second table column of MAP.md and MAP.local.md."""
    out: list[str] = []
    for fp in map_files(map_path):
        try:
            lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for line in lines:
            s = line.strip()
            if not s.startswith("|"):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2 or set(cells[1]) <= set("-: "):
                continue
            out.extend(t.strip() for t in re.findall(r"`([^`]+)`", cells[1]) if t.strip())
    return out


def is_placeholder(token: str) -> bool:
    return bool(re.search(r"[<>{}]|NNN|YYYY|://", token))


def resolve_token(root: str, token: str) -> str:
    t = os.path.expanduser(token.strip())
    if os.name == "nt" and re.match(r"^/[a-zA-Z]/", t):   # Git Bash /c/x -> C:/x
        t = t[1] + ":" + t[2:]
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(root, t))


def token_exists(root: str, token: str) -> bool:
    p = resolve_token(root, token)
    if any(ch in token for ch in "*?["):
        return bool(glob.glob(p))
    return os.path.exists(p)


def norm_rel(path: str, root: str) -> str | None:
    """Path relative to root with forward slashes, or None when outside root."""
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    except ValueError:
        return None
    rel = rel.replace("\\", "/")
    if rel == ".." or rel.startswith("../"):
        return None
    return "" if rel == "." else rel


# ---------- search detection (search_streak, mine_streaks) ----------

def in_code_tree(path: str) -> bool:
    parts = [p.lower() for p in re.split(r"[\\/]+", str(path or "")) if p]
    if any(p in CODE_TREES for p in parts):
        return True
    for i in range(len(parts) - 1):
        if parts[i] == "wp-content" and parts[i + 1] in ("themes", "plugins"):
            return True
    return False


def split_segments(cmd: str) -> list[list[str]]:
    """Command text -> pipelines (split on ; && || newline) -> segments (split on |)."""
    pipes: list[list[str]] = []
    segs: list[str] = []
    buf: list[str] = []
    quote = ""
    s = cmd or ""
    i = 0

    def cut(end_pipe: bool) -> None:
        nonlocal segs, buf
        seg = "".join(buf).strip()
        if seg:
            segs.append(seg)
        buf = []
        if end_pipe and segs:
            pipes.append(segs)
            segs = []

    while i < len(s):
        c = s[i]
        if quote:
            buf.append(c)
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in "'\"":
            quote = c
            buf.append(c)
        elif c in ";\n" or s.startswith("&&", i) or s.startswith("||", i):
            cut(True)
            i += 2 if s.startswith(("&&", "||"), i) else 1
            continue
        elif c == "|" and not "".join(buf).rstrip().endswith(">"):
            cut(False)
        else:
            buf.append(c)
        i += 1
    cut(True)
    return pipes


def words(seg: str) -> list[str]:
    try:
        if "\\" in seg:   # Windows paths: keep backslashes, then drop the quotes
            return [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w
                    for w in shlex.split(seg, posix=False)]
        return shlex.split(seg, posix=True)
    except ValueError:
        return seg.split()


def first_word(ws: list[str]) -> str:
    for w in ws:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w) or w in ("sudo", "command", "&", "time"):
            continue
        return os.path.basename(w.replace("\\", "/")).lower().removesuffix(".exe")
    return ""


def resolve_arg(cwd: str, arg: str) -> str:
    a = arg.strip("'\"")
    a = os.path.expanduser(a.replace("$HOME", "~"))
    if os.name == "nt" and re.match(r"^/[a-zA-Z]/", a):   # Git Bash /c/x -> C:/x
        a = a[1] + ":" + a[2:]
    return os.path.normpath(a if os.path.isabs(a) else os.path.join(cwd or os.getcwd(), a))


def runs_ssh_or_wp(cmd: str) -> bool:
    """True when ssh or wp is the command word of any segment. Such a command works on a server or a WordPress
    install, so it is neither a local search nor a local read. wp-config.php or a wp-content/ path is not it."""
    return any(first_word(words(seg)) in ("ssh", "wp") for pipe in split_segments(cmd) for seg in pipe)


def bash_is_search(cmd: str, cwd: str) -> bool:
    """True when a shell command is a local file search (counted once however many searches it holds)."""
    if runs_ssh_or_wp(cmd):
        return False
    for pipe in split_segments(cmd):
        ws = words(pipe[0])                       # only the head of a pipeline searches files
        fw = first_word(ws)
        if fw not in SEARCH_CMDS:
            continue
        args = [w for w in ws[1:] if not w.startswith("-")]
        if any(in_code_tree(a) for a in args):
            continue
        if fw in ("grep", "rg", "select-string") and args and os.path.isfile(resolve_arg(cwd, args[-1])):
            continue                              # grep -n on a named file: the ID recipe
        return True
    return False


def bash_reads_file(cmd: str, cwd: str) -> bool:
    """True when a pipeline head of a shell command reads a named, existing file (cat/head/tail/sed/
    Get-Content/diff/jq, or grep on a named file). Such a command is a read, so it ends a search streak even
    when another part of it searches. After `cd <dir>`, later file names are resolved from that folder."""
    if runs_ssh_or_wp(cmd):
        return False
    for pipe in split_segments(cmd):
        ws = words(pipe[0])
        fw = first_word(ws)
        if fw == "cd" and len(pipe) == 1:         # a cd inside a pipe runs in a subshell and moves nothing
            dirs = [w for w in ws[1:] if not w.startswith("-")]
            if dirs:
                cwd = resolve_arg(cwd, dirs[0])
            continue
        if fw not in READ_CMDS:
            continue
        for a in ws[1:]:
            if a.startswith("-") or any(ch in a for ch in "*?$`"):
                continue
            try:
                if os.path.isfile(resolve_arg(cwd, a)):
                    return True
            except (OSError, ValueError):
                continue
    return False


def tool_is_search(tool: str, ti: dict, cwd: str) -> bool:
    if tool in ("Glob", "Grep"):
        path = str(ti.get("path") or "")
        if path:
            full = resolve_arg(cwd, path)
            if os.path.isfile(full) or in_code_tree(full):
                return False
        if tool == "Glob" and in_code_tree(str(ti.get("pattern") or "")):
            return False
        return True
    if tool in ("Bash", "PowerShell"):
        return bash_is_search(str(ti.get("command") or ""), cwd)
    return False
