"""UserPromptSubmit and Stop hook: a session past its context limit takes no new work, records its state at
the sources, hands open work to the next session and closes.

The context is read from the session's own transcript: input + cache write + cache read of the latest
main-thread call (routing_lib.context_tokens). Limits come from sherpa_config (CONTEXT_SOFT, CONTEXT_HARD;
environment variables TOKEN_SHERPA_CONTEXT_SOFT / _HARD win over the private config file).

- UserPromptSubmit, context >= SOFT: one line of additionalContext on every prompt: take no new task; finish
  the current one, record state at its sources, hand over, say the session can be archived.
- UserPromptSubmit, context >= HARD: the same, stronger; spawn_model_guard now refuses new subagents.
- Stop, context >= HARD: block the end of the turn once per session, with the close-out recipe. Never twice
  (stop_hook_active, and a per-session marker), so it cannot loop.
Subagent payloads (agent_id) are ignored. The owner's prompt is never blocked. Fails open.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402
from routing_lib import context_tokens, read_stdin  # noqa: E402

CLOSE = ("record every decision, finding and change of state at its one source in the project; start the next "
         "session for anything still open (start_session with an explicit model and a brief that names those "
         "sources); then tell {owner} in one line that this session can be archived")


def k(n: int) -> str:
    return f"{n / 1000:.0f}K" if n >= 1000 else str(n)


def main() -> None:
    data = read_stdin()
    if data.get("agent_id"):
        return
    ctx = context_tokens(data.get("transcript_path") or "")
    if ctx is None:
        return
    soft, hard = cfg.CONTEXT_SOFT, cfg.CONTEXT_HARD
    event = data.get("hook_event_name") or ""
    close = CLOSE.format(owner=cfg.OWNER)

    if event == "UserPromptSubmit":
        if ctx >= hard:
            text = (f"Context {k(ctx)} is past this session's hard limit ({k(hard)}). Take no new work; new "
                    f"subagents are refused. Answer only what closes the session: {close}.")
        elif ctx >= soft:
            text = (f"Context {k(ctx)} is past the working limit ({k(soft)}; hard {k(hard)}). Take no new task in "
                    f"this session: finish the current one, then {close}.")
        else:
            return
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}))
        return

    if event == "Stop" and ctx >= hard and not data.get("stop_hook_active"):
        session = "".join(c for c in str(data.get("session_id") or "") if c.isalnum() or c in "-_")[:80]
        if not session:
            return
        marker = os.path.join(cfg.STATE_DIR, f"ctxclose-{session}")
        if os.path.exists(marker):
            return
        os.makedirs(cfg.STATE_DIR, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(str(ctx))
        print(json.dumps({"decision": "block", "reason": (
            f"Context {k(ctx)} is past this session's hard limit ({k(hard)}). Before this session ends: {close}. "
            f"If that is already done, say so in one line. (This stop happens once per session.)")}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
