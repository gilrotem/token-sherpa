"""Tests for the token-sherpa hooks and tools: drives each hook with synthetic stdin payloads and asserts the
decisions.

    python tests/test_routing.py

Builds a temp project (non-ASCII folder name, .git marker) with MAP.md, logs over 40 KB, a catalog and images.
Hook state goes to a temp folder (TOKEN_SHERPA_STATE), so the run never touches ~/.claude. Everything is
removed at the end.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "hooks")
TOOLS = os.path.join(REPO, "tools", "routing")
STATE = tempfile.mkdtemp(prefix="sherpa-state-")
CONFIG = os.path.join(STATE, "token-sherpa.json")   # never the user's own ~/.claude/token-sherpa.json
ENV = {**os.environ, "TOKEN_SHERPA_STATE": STATE, "PYTHONUTF8": "1",
       "TOKEN_SHERPA_CONFIG": CONFIG}
for _k in [k for k in ENV if k.startswith("TOKEN_SHERPA_") and k not in ("TOKEN_SHERPA_STATE",
                                                                           "TOKEN_SHERPA_CONFIG")]:
    ENV.pop(_k, None)
RUN = uuid.uuid4().hex[:8]
SESSIONS: set[str] = set()
results = {"pass": 0, "fail": 0}


def sid(name: str) -> str:
    s = f"test-routing-{RUN}-{name}"
    SESSIONS.add(s)
    return s


def hook(script: str, payload: dict) -> dict | None:
    p = subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=json.dumps(payload).encode("utf-8"),
                       capture_output=True, timeout=30, env=ENV)
    out = p.stdout.decode("utf-8", "replace").strip()
    return json.loads(out) if out else None


def decision(o):
    return ((o or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def context(o):
    return ((o or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""


def check(name: str, cond: bool, detail="") -> None:
    results["pass" if cond else "fail"] += 1
    print(f"{'PASS' if cond else 'FAIL'}  {name}{'' if cond else '  -> ' + str(detail)[:300]}")


def write(path: str, text: str = "", size: int = 0) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
        if size:
            line = "## D-001 החלטה לדוגמה / sample decision line\n"
            f.write(line * (size // len(line.encode("utf-8")) + 1))
    return path


def main() -> None:
    tmp = tempfile.mkdtemp(prefix="routing-test-")
    proj = os.path.join(tmp, "פרויקט-בדיקה")
    try:
        os.makedirs(os.path.join(proj, ".git"))
        write(os.path.join(proj, "STATUS.md"), "status")
        write(os.path.join(proj, "docs", "x.md"), "x")
        os.makedirs(os.path.join(proj, "brand", "approved"))
        map_ok = ("# MAP\n<!-- Data only -->\n\n| Owner says | Path | Read / status |\n|---|---|---|\n"
                  "| סטטוס / status | `STATUS.md` | read |\n| מסמכים / docs | `docs/` | folder |\n")
        write(os.path.join(proj, "MAP.md"), map_ok)
        sub = os.path.join(proj, "docs")
        base = {"cwd": proj, "transcript_path": "x.jsonl", "permission_mode": "default"}

        # ---------- spawn_model_guard ----------
        s = sid("spawn")
        A = lambda ti, **kw: hook("spawn_model_guard.py", {**base, "session_id": kw.get("session", s),
                                                           "hook_event_name": "PreToolUse", "tool_name": "Agent",
                                                           "tool_input": ti, **kw.get("extra", {})})
        # C-1: every subagent call names its model
        o = A({"subagent_type": "builder", "prompt": "build src/app.ts", "description": "b"})
        check("no model -> deny, says choose by the task", decision(o) == "deny" and "complexity"
              in o["hookSpecificOutput"]["permissionDecisionReason"], o)
        o = A({"subagent_type": "Explore", "model": "", "prompt": "find it"})
        check("empty model -> deny", decision(o) == "deny", o)
        # C-2: no model is tied to a role
        for kind in ("builder", "general-purpose", "Explore", "plugin:developer", "reviewer"):
            o = A({"subagent_type": kind, "model": "opus", "prompt": "work on src/x.ts"})
            check(f"opus on {kind} passes (no role whitelist)", decision(o) is None, o)
        o = A({"subagent_type": "builder", "model": "haiku", "prompt": "build src/x.ts"})
        check("haiku on builder passes", decision(o) is None, o)
        o = A({"subagent_type": "general-purpose", "model": "fable", "prompt": "judge a/b.md"})
        check("fable -> ask", decision(o) == "ask", o)
        o = A({"subagent_type": "builder", "model": "claude-fable-5-2", "prompt": "judge a/b.md"})
        check("fable full id -> ask", decision(o) == "ask", o)
        # C-3: the owner naming a model for the session opens nothing for sub-tasks
        sf = sid("owner-fable")
        write(os.path.join(STATE, f"fable-ok-{sf}"), str(int(time.time())))   # an old intent file
        o = A({"subagent_type": "general-purpose", "model": "fable", "prompt": "judge a/b.md"}, session=sf)
        check("old fable-ok state file does not open fable", decision(o) == "ask", o)
        check("owner_intent.py is gone", not os.path.exists(os.path.join(HOOKS, "owner_intent.py")))
        o = A({"subagent_type": "Explore", "model": "sonnet", "prompt": "find the logo files in docs/"})
        check("MAP reminder fires for Explore", "./MAP.md" in context(o) and decision(o) is None, o)
        o = hook("spawn_model_guard.py", {**base, "cwd": sub, "session_id": s, "tool_name": "Agent",
                                          "tool_input": {"subagent_type": "general-purpose", "model": "sonnet", "prompt": "מצא את הלוגו"}})
        check("MAP reminder fires from subfolder, Hebrew prompt, no path", "../MAP.md" in context(o), o)
        o = A({"subagent_type": "general-purpose", "model": "sonnet", "prompt": "summarise docs/x.md"})
        check("MAP reminder silent when prompt has a path", o is None, o)
        o = A({"subagent_type": "Explore", "model": "sonnet", "prompt": "use MAP.md then find logos"})
        check("MAP reminder silent when prompt names MAP.md", o is None, o)
        o = A({"subagent_type": "Explore", "model": "sonnet", "prompt": "find logos"}, extra={"agent_id": "a1", "agent_type": "x"})
        check("MAP reminder silent inside a subagent", o is None, o)
        o = hook("spawn_model_guard.py", {**base, "cwd": tmp, "session_id": s, "tool_name": "Agent",
                                          "tool_input": {"subagent_type": "Explore", "model": "sonnet", "prompt": "find logos"}})
        check("MAP reminder silent without MAP.md", o is None, o)
        o = hook("spawn_model_guard.py", {**base, "session_id": s, "tool_name": "mcp__ccd_session__start_session",
                                          "tool_input": {"prompt": "do x"}})
        check("start_session without model denied", decision(o) == "deny", o)

        o = hook("spawn_model_guard.py", {**base, "session_id": s, "tool_name": "mcp__ccd_session__start_session",
                                          "tool_input": {"prompt": "do x", "model": "fable"}})
        check("start_session on fable -> ask", decision(o) == "ask", o)
        o = hook("spawn_model_guard.py", {**base, "session_id": s, "tool_name": "mcp__ccd_session__start_session",
                                          "tool_input": {"prompt": "do x", "model": "sonnet"}})
        check("start_session with a model passes", o is None, o)

        # ---------- context limit (context_limit.py + spawn_model_guard) ----------
        def tx(name: str, ctx: int) -> str:
            line = {"type": "assistant", "isSidechain": False, "message": {"id": name, "usage": {
                "input_tokens": 10, "cache_creation_input_tokens": 990, "cache_read_input_tokens": ctx - 1000,
                "output_tokens": 50}}}
            side = {"type": "assistant", "isSidechain": True, "message": {"id": "s", "usage": {
                "input_tokens": 5, "cache_read_input_tokens": 1000}}}
            return write(os.path.join(tmp, f"{name}.jsonl"), json.dumps(line) + chr(10) + json.dumps(side) + chr(10))
        low, mid, high = tx("low", 250_000), tx("mid", 340_000), tx("high", 370_000)
        P = lambda path, **kw: hook("context_limit.py", {**base, "session_id": kw.get("session", s),
                                                         "transcript_path": path,
                                                         "hook_event_name": kw.get("event", "UserPromptSubmit"),
                                                         "prompt": "next task", **kw.get("extra", {})})
        check("context below soft: silent", P(low) is None)
        o = P(mid)
        check("context past soft: no-new-task notice", "Take no new task" in context(o) and "340K" in context(o), o)
        o = P(high)
        check("context past hard: hard notice", "hard limit" in context(o) and "refused" in context(o), o)
        check("context: subagent payload ignored", P(high, extra={"agent_id": "a1"}) is None)
        sc = sid("ctx-stop")
        o = P(high, session=sc, event="Stop")
        check("Stop past hard: blocks once with the close-out", (o or {}).get("decision") == "block"
              and "archived" in (o or {}).get("reason", ""), o)
        check("Stop past hard: not a second time", P(high, session=sc, event="Stop") is None)
        check("Stop with stop_hook_active: never blocks", P(high, session=sid("ctx-active"), event="Stop",
                                                           extra={"stop_hook_active": True}) is None)
        check("Stop below hard: silent", P(mid, session=sid("ctx-mid"), event="Stop") is None)
        o = A({"subagent_type": "builder", "model": "sonnet", "prompt": "build src/x.ts"},
              extra={"transcript_path": high})
        check("Agent past hard: denied, points to the next session", decision(o) == "deny"
              and "start_session" in o["hookSpecificOutput"]["permissionDecisionReason"], o)
        # Probe 2026-12-08 (session eed04712): the session's first call. PreToolUse fired before the assistant
        # line carrying that call's usage was written, so no usage was found and the Agent call passed.
        first = write(os.path.join(tmp, "first.jsonl"), json.dumps({"type": "user", "message": {"content": "go"}}) + chr(10))
        call_line = {"type": "assistant", "isSidechain": False, "message": {"id": "m1", "usage": {
            "input_tokens": 2, "cache_creation_input_tokens": 21147, "cache_read_input_tokens": 24055},
            "content": [{"type": "tool_use", "id": "toolu_first", "name": "Agent"}]}}

        def late_write():
            time.sleep(0.6)
            with open(first, "a", encoding="utf-8") as f:
                f.write(json.dumps(call_line) + chr(10))
        import threading
        threading.Thread(target=late_write).start()
        p3 = subprocess.run([sys.executable, os.path.join(HOOKS, "spawn_model_guard.py")],
                            input=json.dumps({**base, "session_id": s, "transcript_path": first,
                                              "tool_use_id": "toolu_first", "tool_name": "Agent",
                                              "tool_input": {"subagent_type": "general-purpose", "model": "haiku",
                                                             "prompt": "list files in docs/"}}).encode(),
                            capture_output=True, timeout=30,
                            env={**ENV, "TOKEN_SHERPA_CONTEXT_SOFT": "1k", "TOKEN_SHERPA_CONTEXT_HARD": "2k"})
        check("first call of a session, usage line written after PreToolUse: Agent denied past hard",
              b'"deny"' in p3.stdout and b"hard limit" in p3.stdout, p3.stdout)
        o = A({"subagent_type": "builder", "model": "sonnet", "prompt": "build src/x.ts"},
              extra={"transcript_path": mid})
        check("Agent past soft only: passes", decision(o) is None, o)
        o = A({"subagent_type": "builder", "model": "sonnet", "prompt": "build src/x.ts"},
              extra={"transcript_path": high, "agent_id": "a1"})
        check("Agent from inside a subagent: no context refusal", decision(o) is None, o)
        o = hook("spawn_model_guard.py", {**base, "session_id": s, "transcript_path": high,
                                          "tool_name": "mcp__ccd_session__start_session",
                                          "tool_input": {"prompt": "continue x", "model": "sonnet"}})
        check("start_session past hard: open (the hand-over route)", o is None, o)
        p2 = subprocess.run([sys.executable, os.path.join(HOOKS, "context_limit.py")],
                            input=json.dumps({**base, "session_id": s, "transcript_path": low,
                                              "hook_event_name": "UserPromptSubmit"}).encode(),
                            capture_output=True, timeout=30,
                            env={**ENV, "TOKEN_SHERPA_CONTEXT_SOFT": "1k", "TOKEN_SHERPA_CONTEXT_HARD": "2000"})
        check("env override: tiny limits fire on a small session", b"hard limit" in p2.stdout, p2.stdout)

        # ---------- instruction_bash_guard ----------
        I = lambda cmd: decision(hook("instruction_bash_guard.py", {**base, "session_id": s, "tool_name": "Bash",
                                                                     "tool_input": {"command": cmd}}))
        check("instruction guard: sed -i on CLAUDE.md asks", I("sed -i 's/a/b/' CLAUDE.md") == "ask")
        check("instruction guard: python write to rules asks",
              I("python -c \"open('./.claude/rules/x.md','w').write('y')\"") == "ask")
        check("instruction guard: cat CLAUDE.md passes", I("cat CLAUDE.md") is None)
        check("instruction guard: grep with 2>/dev/null passes", I("grep -n MAP CLAUDE.md 2>/dev/null") is None)

        # ---------- read_size_guard ----------
        log = write(os.path.join(proj, "spec", "DECISIONS.md"), size=50_000)
        jl = write(os.path.join(proj, "runs.jsonl"), size=50_000)
        big = write(os.path.join(proj, "notes", "STATE.md"), size=50_000)
        small_log = write(os.path.join(proj, "CHANGELOG.md"), size=1_000)
        sr = sid("read")
        R = lambda ti, **kw: hook("read_size_guard.py", {**base, "session_id": sr, "tool_name": "Read",
                                                         "hook_event_name": "PreToolUse", "tool_input": ti, **kw})
        o1, o2 = R({"file_path": log}), R({"file_path": log})
        check("log whole read hard deny (twice, Hebrew path)", decision(o1) == "deny" and decision(o2) == "deny", (o1, o2))
        check("log deny text has grep -n recipe", "grep -n" in o1["hookSpecificOutput"]["permissionDecisionReason"])
        check("log limit 1000 denied", decision(R({"file_path": log, "offset": 10, "limit": 1000})) == "deny")
        check("log offset+limit 400 passes", R({"file_path": log, "offset": 10, "limit": 400}) is None)
        check("log limit-only 200 passes", R({"file_path": jl, "limit": 200}) is None)
        check("log offset without limit denied", decision(R({"file_path": jl, "offset": 50})) == "deny")
        check("log hard deny applies to subagents", decision(R({"file_path": jl}, agent_id="a1")) == "deny")
        check("small log passes", R({"file_path": small_log}) is None)
        b1, b2 = R({"file_path": big}), R({"file_path": big})
        check("other big file: speed bump once then pass", decision(b1) == "deny" and b2 is None, (b1, b2))
        os.makedirs(STATE, exist_ok=True)
        write(CONFIG, json.dumps({"OWNER": "Dana", "READ_SKIP": ["decisions.md"], "READ_SKIP_PLUGIN": "kp"}))
        check("config file: READ_SKIP_PLUGIN set, plugin off -> log still denied",
              decision(R({"file_path": log})) == "deny")
        write(os.path.join(proj, ".claude", "settings.json"), json.dumps({"enabledPlugins": {"kp@market": True}}))
        check("config file: plugin enabled in project -> left to that plugin", R({"file_path": log}) is None)
        os.remove(os.path.join(proj, ".claude", "settings.json"))
        os.remove(CONFIG)

        # ---------- bash_log_guard ----------
        B = lambda cmd, tool="Bash": decision(hook("bash_log_guard.py", {**base, "session_id": sr, "tool_name": tool,
                                                                          "tool_input": {"command": cmd}}))
        for cmd in ["grep -n 'D-001' spec/DECISIONS.md", "rg -n foo runs.jsonl", "sed -n '10,300p' spec/DECISIONS.md",
                    "head -n 50 spec/DECISIONS.md", "tail -n 400 runs.jsonl", "tail runs.jsonl",
                    "echo '## D-002' >> spec/DECISIONS.md", "git log -p spec/DECISIONS.md", "ls -la spec/DECISIONS.md",
                    "cat spec/DECISIONS.md | grep D-001", "wc -l runs.jsonl", f"stat '{log}'",
                    "cat CHANGELOG.md", "cat missing/DECISIONS.md",
                    # false denies seen in live sessions (2026-12-04..08)
                    "n=$(grep -n '^## D-001' spec/DECISIONS.md | cut -d: -f1); sed -n \"${n},$((n+18))p\" spec/DECISIONS.md | awk 'NR==1'",
                    "sed -n \"$(grep -n '^## D-001' spec/DECISIONS.md | cut -d: -f1),+25p\" spec/DECISIONS.md",
                    "sed -n '854,890p;5275,5300p;7697,7716p' spec/DECISIONS.md",
                    "grep -c \"\" spec/DECISIONS.md", "grep -l '' spec/DECISIONS.md",
                    "python -c \"import json\nfor l in open('runs.jsonl'): print(json.loads(l)['id'])\"",
                    "node read.js runs.jsonl"]:
            check(f"bash allow: {cmd[:60]}", B(cmd) is None)
        for cmd in ["cat spec/DECISIONS.md", "sed '1,99999p' spec/DECISIONS.md", "sed -n '1,9999p' spec/DECISIONS.md",
                    "head -n 5000 runs.jsonl", "tail -n +5 runs.jsonl", "awk '{print}' runs.jsonl",
                    "python -c \"import json; print(open('runs.jsonl').read())\"",
                    "sed -n '1,300p;400,700p' spec/DECISIONS.md", "sed -n '1,$p' spec/DECISIONS.md",
                    "less spec/DECISIONS.md", "grep '' spec/DECISIONS.md", f"cat \"{log}\"",
                    "cd x; cat spec/DECISIONS.md | sort"]:
            check(f"bash deny: {cmd[:60]}", B(cmd) == "deny")
        check("powershell allow: Get-Content -TotalCount 100", B("Get-Content spec/DECISIONS.md -TotalCount 100", "PowerShell") is None)
        check("powershell allow: Select-String", B("Select-String -Pattern 'D-001' -Path spec/DECISIONS.md", "PowerShell") is None)
        check("powershell deny: Get-Content whole", B("Get-Content spec/DECISIONS.md", "PowerShell") == "deny")
        check("powershell deny: gc -Tail 5000", B("gc runs.jsonl -Tail 5000", "PowerShell") == "deny")
        check("powershell allow: gc | Select-Object -First 20", B("gc runs.jsonl | Select-Object -First 20", "PowerShell") is None)

        # ---------- check_map ----------
        C = lambda cwd: hook("check_map.py", {"cwd": cwd, "session_id": sr, "hook_event_name": "SessionStart",
                                              "source": "startup"})
        check("check_map silent when clean", C(proj) is None, C(proj))
        check("check_map silent with no MAP.md", C(tmp) is None)
        write(os.path.join(proj, "brand", "CATALOG.md"), "# CATALOG\n")
        old = time.time() - 3600
        os.utime(os.path.join(proj, "brand", "CATALOG.md"), (old, old))
        write(os.path.join(proj, "brand", "approved", "hero-1.png"), "png")
        write(os.path.join(proj, "MAP.md"), map_ok + "| שבור / broken | `old/gone.md` | x |\n"
              "| בנק נכסים / assets | `brand/CATALOG.md` | grep |\n" + ("<!-- pad -->\n" * 700))
        o = C(proj)
        ctx = context(o)
        check("check_map reports broken path", "MAP broken: old/gone.md" in ctx, ctx)
        check("check_map reports oversize", "MAP over 8KB" in ctx, ctx)
        check("check_map reports stale catalog", "Stale catalog: brand/CATALOG.md (1 newer image)" in ctx, ctx)
        check("check_map stays short", len(ctx.splitlines()) <= 6, ctx)
        cli = subprocess.run([sys.executable, os.path.join(HOOKS, "check_map.py"), proj], capture_output=True, env=ENV)
        check("check_map CLI prints the same", "MAP broken" in cli.stdout.decode("utf-8", "replace"), cli.stdout)
        write(os.path.join(proj, "MAP.md"), map_ok + "| בנק נכסים / assets | `brand/` | catalog |\n")

        # ---------- search_streak ----------
        st = sid("streak")
        S = lambda tool, ti, event="PreToolUse", **kw: hook("search_streak.py", {**base, "session_id": st,
                                                             "hook_event_name": event, "tool_name": tool,
                                                             "tool_input": ti, **kw})
        outs = [S("Grep", {"pattern": "logo"}) for _ in range(2)]
        check("streak silent at 1-2", outs == [None, None], outs)
        o3 = S("Glob", {"pattern": "**/*.png"})
        check("streak warns at 3", "3 searches in a row" in context(o3) and decision(o3) is None, o3)
        S("Bash", {"command": "find . -name '*.md' | head; ls brand"})
        o5 = S("PowerShell", {"command": "Get-ChildItem -Recurse"})
        check("streak still warns at 5 (PowerShell)", "5 searches" in context(o5) and decision(o5) is None, o5)
        check("subagent search exempt", S("Grep", {"pattern": "x"}, agent_id="a1") is None)
        check("ssh command exempt", S("Bash", {"command": "ssh host 'grep -r x /var/www'"}) is None)
        check("non-search Bash exempt", S("Bash", {"command": "git status"}) is None)
        check("grep in a pipe tail exempt", S("Bash", {"command": "git log | grep fix"}) is None)
        check("single-file Grep exempt", S("Grep", {"pattern": "D-001", "path": log}) is None)
        check("code-tree Grep exempt", S("Grep", {"pattern": "x", "path": os.path.join(proj, "src")}) is None)
        o6 = S("Grep", {"pattern": "z"})
        check("streak denies at 6", decision(o6) == "deny" and "6 searches" in o6["hookSpecificOutput"]["permissionDecisionReason"], o6)
        S("Read", {"file_path": log}, event="PostToolUse", agent_id="a1")
        check("subagent Read does not reset", decision(S("Grep", {"pattern": "z"})) == "deny")
        S("Read", {"file_path": log}, event="PostToolUse")
        check("reset on Read", S("Grep", {"pattern": "a"}) is None)
        S("Grep", {"pattern": "b"})
        S("Grep", {"pattern": "c"})
        hook("search_streak.py", {**base, "session_id": st, "hook_event_name": "UserPromptSubmit", "prompt": "איפה הלוגו?"})
        check("reset on prompt", S("Grep", {"pattern": "d"}) is None)
        S("Grep", {"pattern": "e"})
        check("shell read in the same command is a read, not a search",
              S("Bash", {"command": f"ls brand; cat \"{log}\" | head -5"}) is None)
        S("Grep", {"pattern": "f"})
        S("Grep", {"pattern": "g"})
        oh = S("Grep", {"pattern": "h"})
        check("streak counts from zero after a shell read", "3 searches" in context(oh), oh)
        check("bash grep -n on a named file is a read and resets",
              S("Bash", {"command": f"grep -n D-001 \"{log}\""}) is None and S("Grep", {"pattern": "i"}) is None)

        # ---------- map_register ----------
        sm = sid("register")
        M = lambda fp: hook("map_register.py", {**base, "session_id": sm, "hook_event_name": "PostToolUse",
                                                "tool_name": "Write", "tool_input": {"file_path": fp}})
        o = M(os.path.join(proj, "תשובות-לקוח", "2026-12-04.md"))
        check("map_register fires on unmapped Hebrew folder", "New folder תשובות-לקוח/ is not in MAP.md" in context(o), o)
        check("map_register once per folder", M(os.path.join(proj, "תשובות-לקוח", "other.md")) is None)
        check("map_register silent in mapped folder subtree", M(os.path.join(proj, "docs", "deep", "a.md")) is None)
        check("map_register silent in mapped brand/", M(os.path.join(proj, "brand", "drafts", "a.png")) is None)
        for ign in ["src/a.ts", "tests/t.py", "tmp/x.md", "my-scratch/a.md", "scratch/a.md",
                    "verify/a.json", "dist/a.js"]:
            check(f"map_register silent on ignored {ign}", M(os.path.join(proj, *ign.split("/"))) is None)
        check("map_register silent at root", M(os.path.join(proj, "NEW.md")) is None)
        check("map_register silent outside MAP root", M(os.path.join(tmp, "elsewhere", "a.md")) is None)
        write(os.path.join(proj, "MAP.local.md"), "| x | y | z |\n|---|---|---|\n| פרטי | `private/` | local |\n")
        check("map_register honours MAP.local.md", M(os.path.join(proj, "private", "a.md")) is None)
        o = M(os.path.join(proj, "STATUS-2", "a.md"))
        check("file row does not cover a sibling folder", "STATUS-2/" in context(o), o)
        o = hook("map_register.py", {**base, "cwd": tmp, "session_id": sm, "tool_name": "Write",
                                     "tool_input": {"file_path": os.path.join(tmp, "q", "a.md")}})
        check("map_register silent without MAP.md", o is None)

        # ---------- catalog.py ----------
        cat_dir = os.path.join(tmp, "assets")
        write(os.path.join(cat_dir, "approved", "hero-1.png"), "x")
        write(os.path.join(cat_dir, "round1", "rejects", "hero-2.jpg"), "x")
        write(os.path.join(cat_dir, "verify", "shot.png"), "x")
        write(os.path.join(cat_dir, "round1", "runs.jsonl"),
              json.dumps({"prompt": "תמונת hero על שולחן", "dest": "C:\\x\\hero-2.jpg"}) + "\n")
        c = subprocess.run([sys.executable, os.path.join(TOOLS, "catalog.py"), cat_dir], capture_output=True, env=ENV)
        text = open(os.path.join(cat_dir, "CATALOG.md"), encoding="utf-8").read()
        check("catalog lists images, skips verify/", "hero-1.png" in text and "shot.png" not in text, text)
        check("catalog status + prompt + round", "| rejects |" in text and "תמונת hero" in text and "round 1" in text, text)
        chk = subprocess.run([sys.executable, os.path.join(TOOLS, "catalog.py"), cat_dir, "--check"], capture_output=True, env=ENV)
        check("catalog --check fresh", chk.returncode == 0, chk.stdout)
        time.sleep(0.05)
        write(os.path.join(cat_dir, "drafts", "new.webp"), "x")
        chk = subprocess.run([sys.executable, os.path.join(TOOLS, "catalog.py"), cat_dir, "--check"], capture_output=True, env=ENV)
        check("catalog --check stale after new image", chk.returncode == 1, chk.stdout)
        ms = subprocess.run([sys.executable, os.path.join(TOOLS, "mine_streaks.py"), "--days", "1", "--project",
                             "no-such-project-xyz", "--map", proj], capture_output=True, env=ENV)
        check("mine_streaks runs from the repo (imports routing_lib)", ms.returncode == 0
              and "MAP rows not modified" in ms.stdout.decode("utf-8", "replace"), ms.stderr[-300:])
        print("\n--- catalog.py output ---\n" + c.stdout.decode("utf-8", "replace") + text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(STATE, ignore_errors=True)
        print(f"\ncleanup: temp removed={not os.path.exists(tmp)}, state removed={not os.path.exists(STATE)}")
    print(f"\n{results['pass']} passed, {results['fail']} failed")
    sys.exit(1 if results["fail"] else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
