"""UserPromptSubmit hook: remember, per session, that the owner's own message named the top or build tier.

spawn_model_guard reads this so an explicit request ("run a fable subagent to judge this") is never blocked,
while a top-tier spawn the owner did not ask for still stops for a one-click approval. Only the owner's typed
prompt reaches this hook, so text inside files or tool output cannot set it; messages relayed from other
sessions can, which only turns an ask into a pass for one turn. Model names and aliases (other languages
included) come from sherpa_config.py. Silent; fails open.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sherpa_config as cfg  # noqa: E402


def main() -> None:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    prompt = str(data.get("prompt") or "")
    session = "".join(c for c in str(data.get("session_id") or "") if c.isalnum() or c in "-_")[:80]
    if not session:
        return
    names = cfg.model_patterns()
    hits = [name for name, rx in names.items() if rx.search(prompt)]
    # Scope: the turn the owner asked in. A later message that does not name the model clears it.
    for name in names:
        if name not in hits:
            try:
                os.remove(os.path.join(cfg.STATE_DIR, f"{name}-ok-{session}"))
            except OSError:
                pass
    if not hits:
        return
    os.makedirs(cfg.STATE_DIR, exist_ok=True)
    for name in hits:
        with open(os.path.join(cfg.STATE_DIR, f"{name}-ok-{session}"), "w", encoding="utf-8") as f:
            f.write(str(int(time.time())))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
