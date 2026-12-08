"""PreToolUse hook on Agent (and the desktop app's start_session tool): every subagent and every new
session names its model, chosen for the task; the top tier asks first.

The rule it serves: the model (and thinking level) is chosen per task by four things: complexity, the
capability it needs, the quality it must reach, and efficiency. No model is tied to a role, and the model
the owner picks for a session serves that session only: it opens nothing for its sub-tasks.

- Agent from a main session whose context is past CONTEXT_HARD -> deny: no new delegations; record state and
  hand the open work to the next session (start_session stays open for that).
- Agent with no `model` -> deny: name the model in the call, chosen for this task. An agent file's default
  is a starting point, never the silent choice.
- Agent on the top tier -> "ask" (one-click approval), always, whatever the session runs on and whatever
  the owner said in the session.
- Any other explicit model passes. A mechanism can force the choice to be made; it cannot judge it.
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402

PATH_LIKE = re.compile(r"[\w.~:-]+[\\/][\w.\-\\/]*|\b[\w-]+\.(md|py|json|jsonl|js|mjs|ts|tsx|jsx|php|html|css|"
                       r"txt|csv|yml|yaml|toml)\b", re.I)

CHOOSE = ("chosen for this task by its complexity, the capability it needs, the quality it must reach, "
          "and efficiency")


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
    top = cfg.TOP_MODEL

    if tool in ("Agent", "Task"):  # "Task" in older Claude Code versions
        if not data.get("agent_id"):
            from routing_lib import call_context
            ctx = call_context(data.get("transcript_path") or "", str(data.get("tool_use_id") or ""))
            if ctx is not None and ctx >= cfg.CONTEXT_HARD:
                out("deny", f"This session's context ({ctx // 1000}K) is past its hard limit "
                            f"({cfg.CONTEXT_HARD // 1000}K): it takes no new delegations. Record state at its "
                            f"sources and start the next session (start_session, explicit model, a brief) for "
                            f"the open work.")
                return
        if not model:
            out("deny", f"Name the subagent's model in the call (`model`), {CHOOSE}. An agent file's "
                        f"default is a starting point, not the choice.")
            return
        if top and top in model:
            out("ask", f"A {top} subagent. The session's own model opens nothing for its sub-tasks. "
                       f"Allow if {cfg.OWNER} wants {top} for this task.")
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
            out("deny", f"Set the new session's model explicitly, {CHOOSE}; otherwise it inherits this "
                        f"session's model.")
        elif top and top in model:
            out("ask", f"This starts a session on {top}. Allow if {cfg.OWNER} wants {top} for that task.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
