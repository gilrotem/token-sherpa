"""Instruction files Claude Code loads at session start for a folder, with a token estimate.

    python chain.py <folder> [<folder> ...]

Collects the user-level ~/.claude/CLAUDE.md and ~/.claude/rules/*.md, then walks from the drive root down to
the folder collecting CLAUDE.md, CLAUDE.local.md, .claude/CLAUDE.md and .claude/rules/*.md, and follows
@imports recursively. Tokens are estimated (ASCII ~4 chars/token, other scripts ~1.6 chars/token).
Read-only. Stdlib only.
"""
import os
import re
import sys

HOME = os.path.expanduser("~")
IMPORT = re.compile(r"(?m)^\s*@([~\w./\\:-][^\s]*)")


def tokens(text: str) -> int:
    a = sum(1 for ch in text if ord(ch) < 128)
    return int(a / 4 + (len(text) - a) / 1.6)


def load(path: str, seen: set, depth: int = 0) -> list:
    path = os.path.normpath(os.path.expanduser(path))
    if path in seen or not os.path.isfile(path):
        return []
    seen.add(path)
    text = open(path, encoding="utf-8", errors="replace").read()
    out = [(depth, path, tokens(text))]
    for m in IMPORT.finditer(text):
        ref = m.group(1)
        target = ref if os.path.isabs(os.path.expanduser(ref)) else os.path.join(os.path.dirname(path), ref)
        out += load(target, seen, depth + 1)
    return out


def rules(folder: str, seen: set) -> list:
    out = []
    if os.path.isdir(folder):
        for r in sorted(os.listdir(folder)):
            if r.endswith(".md"):
                out += load(os.path.join(folder, r), seen)
    return out


def chain(folder: str) -> list:
    seen: set = set()
    files = load(os.path.join(HOME, ".claude", "CLAUDE.md"), seen)
    files += rules(os.path.join(HOME, ".claude", "rules"), seen)
    dirs, d = [], os.path.abspath(folder)
    while True:
        dirs.append(d)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    for d in reversed(dirs):
        for name in ("CLAUDE.md", "CLAUDE.local.md", os.path.join(".claude", "CLAUDE.md")):
            files += load(os.path.join(d, name), seen)
        files += rules(os.path.join(d, ".claude", "rules"), seen)
    return files


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    folders = sys.argv[1:] or [os.getcwd()]
    for folder in folders:
        files = chain(folder)
        total = sum(t for _, _, t in files)
        print(f"\n## {folder.replace(HOME, '~')}: {len(files)} files, ~{total / 1000:.1f}K tokens")
        for depth, path, t in files:
            print(f"   {'  ' * depth}{t / 1000:5.1f}K  {path.replace(HOME, '~')}")


if __name__ == "__main__":
    main()
