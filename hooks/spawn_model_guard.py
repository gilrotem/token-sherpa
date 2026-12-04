"""PreToolUse hook on Agent (and the desktop app's start_session tool): no silent top-tier subagent, and the
build tier only where something is built.

The rule it enforces: subagents run on the build tier (code and builds), the read tier (reading, review,
research) or the mechanical tier; a new session gets its model set explicitly, so it never inherits the
expensive tier of the session that started it. Names come from sherpa_config.py.

- The owner's explicit word wins: when the owner's own message in this turn named the top or build tier
  (owner_intent.py, UserPromptSubmit), that model passes for that turn.
- Agent on the top tier that the owner did not ask for -> "ask" (one-click approval), never a hard deny.
- Agent on the build tier: an explicit model passes only for agent types in the whitelist
  (sherpa_config.opus_ok(): builders and your role agents) or when the owner named it; otherwise deny with
  where the call belongs. A call without `model` is left alone: the agent's own definition sets it, else
  CLAUDE_CODE_SUBAGENT_MODEL applies.
- MAP reminder: on an allowed Agent call from the main session, when a MAP.md resolves from cwd, the prompt
  does not mention MAP.md, and the agent is Explore or the prompt names no path, add one line of
  additionalContext asking to pass MAP.md's path and rows. Never denies.
- start_session with a fresh context: deny when `model` is missing (it would inherit the caller's model);
  ask when it names the top tier. Forks, cloud starts, offers (title only) and plain proposal starts pass.
Fails open: any error allows the call.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402

WINDOW = 3600  # an explicit request from the owner holds for at most an hour of the session

PATH_LIKE = re.compile(r"[\w.~:-]+[\\/][\w.\-\\/]*|\b[\w-]+\.(md|py|json|jsonl|js|mjs|ts|tsx|jsx|php|html|css|"
                       r"txt|csv|yml|yaml|toml)\b", re.I)


def owner_asked(session: str, name: str) -> bool:
    """True when the owner's own message in this session named this model within WINDOW (owner_intent.py)."""
    session = "".join(c for c in str(session or "") if c.isalnum() or c in "-_")[:80]
    try:
        with open(os.path.join(cfg.STATE_DIR, f"{name}-ok-{session}"), encoding="utf-8") as f:
            return time.time() - int(f.read()) < WINDOW
    except Exception:
        return False


def out(decision: str, reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": decision,
                                             "permissionDecisionReason": reason}}))


def map_reminder(data: dict, ti: dict) -> None:
    """One line of context when the brief should carry MAP.md. Silent on any doubt."""
    try:
        if data.get("agent_id"):
            return
        prompt = str(ti.get("prompt") or "")
        if "map.md" in prompt.lower():
            return
        kind = str(ti.get("subagent_type") or "").strip()
        if kind.lower() != "explore" and PATH_LIKE.search(prompt):
            return
        from routing_lib import find_map
        cwd = data.get("cwd") or os.getcwd()
        mp = find_map(cwd)
        if not mp:
            return
        rel = os.path.relpath(os.path.dirname(mp), cwd).replace("\\", "/")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": (
            f"This project has {rel}/MAP.md: pass its path and the rows that matter to the subagent "
            "(Explore does not load CLAUDE.md).")}}))
    except Exception:
        return


def main() -> None:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception:
        return
    tool = data.get("tool_name") or ""
    ti = data.get("tool_input") or {}
    model = str(ti.get("model") or "").strip().lower()
    top, build = cfg.TOP_MODEL, cfg.BUILD_MODEL

    if tool in ("Agent", "Task"):  # "Task" in older Claude Code versions
        sid = data.get("session_id") or ""
        if top and top in model:
            if owner_asked(sid, top):
                map_reminder(data, ti)
                return  # the owner asked for the top tier: the owner's instruction wins
            out("ask", f"A {top} subagent {cfg.OWNER} did not ask for in this session. Default is {build} "
                       f"(code), {cfg.READ_MODEL} (reading, review, research) or {cfg.MECH_MODEL} (mechanical). "
                       f"Allow if {cfg.OWNER} wants {top} here.")
            return
        if build and build in model:
            kind = str(ti.get("subagent_type") or "").strip().lower()
            if kind not in cfg.opus_ok() and not owner_asked(sid, build):
                out("deny", f"{build} runs only builders and role agents ('{kind or 'general-purpose'}' is not "
                            f"one). Reading, research, review, audits: omit model (runs {cfg.READ_MODEL}). "
                            f"Mechanical work: subagent_type mechanic. Code and builds: subagent_type builder "
                            f"with model {build}.")
                return
        map_reminder(data, ti)
        return

    if tool.endswith("start_session"):
        if ti.get("context") == "fork" or ti.get("target") == "cloud":
            return
        if ti.get("proposal_id") and not ti.get("prompt"):
            return
        if ti.get("initiation") == "offer" and not ti.get("prompt"):
            return
        if not model:
            out("deny", f"Set the new session's model explicitly: {cfg.READ_MODEL} for reading, review or "
                        f"research, {build} for code, {cfg.MECH_MODEL} for mechanical work; {top} only for "
                        f"planning {cfg.OWNER} asked for.")
        elif top and top in model and not owner_asked(data.get("session_id") or "", top):
            out("ask", f"This starts a session on {top}. {top} is for planning and judging only.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
