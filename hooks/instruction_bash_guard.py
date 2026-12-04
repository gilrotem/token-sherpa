"""PreToolUse hook on Bash and PowerShell: a shell command that writes to an instruction file asks the owner.

Permission rules such as "ask" on Edit(**/CLAUDE.md), Edit(**/CLAUDE.local.md) and Edit(**/.claude/rules/**)
only see the Edit and Write tools. An agent that applies a change through the shell (python, sed) never
triggers them. This hook closes that path: when a command names one of those files (or a profile in
~/.claude/profiles/) and the command can write (redirect, sed -i, tee, cp/mv/rm, Set-Content, Out-File,
Add-Content, a script that opens a file for writing, git checkout/restore of the file), it returns "ask":
the owner sees one Allow prompt. Reads (cat, grep, head, git diff/log/show/add/commit) pass silently.
Main sessions and subagents alike. Fails open.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402

PROTECTED = re.compile(
    r"(CLAUDE\.local\.md|CLAUDE\.md(?!\.template)|[\\/]\.claude[\\/]rules[\\/]|[\\/]\.claude[\\/]profiles[\\/][^\\/\s'\"]+\.md)",
    re.I)
WRITES = re.compile(
    r"(>>?|"                                   # shell redirect
    r"\bsed\s+(-[a-z]*i|--in-place)|\bperl\s+-[a-z]*i|"
    r"\btee\b|\b(cp|mv|rm|install|truncate|dd)\s|"
    r"\b(Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item)\b|"
    r"\bsc\s|\bac\s|"
    r"open\([^)]*['\"][wax+]|write_text|write_bytes|\.write\(|writeFile|appendFile|"
    r"os\.replace|os\.rename|shutil\.|"
    r"\bgit\s+(checkout|restore|apply|stash\s+pop|reset\s+--hard))",
    re.I)


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return
    cmd = str((data.get("tool_input") or {}).get("command") or "")
    m = PROTECTED.search(cmd)
    if not m:
        return
    # Redirects that discard output are not writes.
    probe = re.sub(r"\d?>>?\s*(/dev/null|\$null|NUL\b)|\d>&\d|&>\s*/dev/null", " ", cmd, flags=re.I)
    if not WRITES.search(probe):
        return
    # Any other write next to a protected name is asked: one click is cheaper than a silent rule change.
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": (
            f"This shell command may change an instruction file ({m.group(1).strip(chr(92) + '/')}). "
            f"Instruction files change only with {cfg.OWNER}'s approval of the wording; Allow if it was approved."),
    }}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
