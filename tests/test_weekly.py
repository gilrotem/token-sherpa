"""Tests for tools/measure/weekly.py on a synthetic transcript tree (never reads ~/.claude).

    python tests/test_weekly.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from datetime import timedelta, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "tools", "measure"))
os.environ["TOKEN_SHERPA_CONFIG"] = os.path.join(tempfile.gettempdir(), "no-such-token-sherpa.json")
os.environ.pop("TOKEN_SHERPA_PRICES_JSON", None)                # never the user's own config or prices
import weekly  # noqa: E402

TZ = timezone(timedelta(hours=2))


def call(mid, ts, model="claude-opus-x", ctx=(10, 1000, 100000), out=50, content=None, side=False):
    return {"type": "assistant", "timestamp": ts, "requestId": "r" + mid, "isSidechain": side, "uuid": "u" + mid,
            "message": {"id": mid, "model": model, "content": content or [],
                        "usage": {"input_tokens": ctx[0], "cache_creation_input_tokens": ctx[1],
                                  "cache_read_input_tokens": ctx[2], "output_tokens": out}}}


def tool(tid, name, inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def result(tid, ts, text, err=True):
    return {"type": "user", "timestamp": ts, "uuid": "res" + tid,
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "is_error": err, "content": text}]}}


def main() -> None:
    root = tempfile.mkdtemp(prefix="sherpa-weekly-")
    try:
        proj = os.path.join(root, "C--proj-alpha")
        os.makedirs(os.path.join(proj, "s1", "subagents"))
        main_lines = [
            call("m1", "2026-12-01T10:00:00Z", content=[tool("t1", "Bash", {"command": "cd x && ls -la"})]),
            call("m1", "2026-12-01T10:00:00Z"),                     # duplicate line of the same call
            call("m2", "2026-12-01T10:01:00Z", model="<synthetic>"),  # not a real call
            call("m3", "2026-12-01T10:02:00Z", content=[tool("t2", "Read", {"file_path": "big.md"})]),
            result("t2", "2026-12-01T10:02:01Z", "PreToolUse:Read hook error: big.md is 84 KB, read a part"),
            call("m4", "2026-12-01T10:03:00Z", content=[tool("t3", "Read", {"file_path": "big.md"})]),
            call("m5", "2026-12-01T10:04:00Z", content=[tool("t4", "Agent", {"subagent_type": "reader",
                                                                             "model": "sonnet"})]),
            {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-01T10:05:00Z", "uuid": "cb1"},
            {"type": "user", "isCompactSummary": True, "timestamp": "2026-12-01T10:05:01Z", "uuid": "cs1",
             "message": {"content": "summary"}},
            call("m6", "2026-12-08T10:00:00Z"),                     # outside both windows
        ]
        with open(os.path.join(proj, "s1.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in main_lines) + "\n")
        sub_lines = [call("a1", "2026-12-05T09:00:00Z", model="claude-sonnet-x", ctx=(5, 0, 200000), side=True,
                          content=[tool("t9", "Grep", {"pattern": "x"})])]
        with open(os.path.join(proj, "s1", "subagents", "agent-1.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(x) for x in sub_lines) + "\n")

        weekly.ROOT = root
        wins = [weekly.Win("A", *weekly.parse_window("2026-11-27:2026-12-04", TZ)),
                weekly.Win("B", *weekly.parse_window("2026-12-04:2026-12-08", TZ))]
        weekly.scan(wins, [], weekly.load_prices())
        a, b = weekly.metrics(wins[0]), weekly.metrics(wins[1])

        assert a["all"]["calls"] == 4, a["all"]["calls"]           # m1, m3, m4, m5
        assert a["main"]["sessions"] == 1
        assert b["sub"]["calls"] == 1 and b["main"]["calls"] == 0
        assert a["compaction"]["events"] == 1, a["compaction"]
        assert a["hooks"]["denies"] == 1 and a["hooks"]["retries_after_deny"] == 1, a["hooks"]
        assert a["all"]["tool_calls"] == 4 and abs(a["all"]["search_share"] - 0.25) < 1e-9
        assert a["subagent"]["by_type_model"] == {"reader | sonnet": 1}
        assert b["all"]["long_150k"] == 1.0 and b["all"]["long_300k"] == 0.0
        assert a["main"]["routing"]["opus"]["call_share"] == 1.0
        assert b["sub"]["routing"]["sonnet"]["cost_share"] == 1.0
        assert a["startup"]["sessions"] == 1
        assert a["all"]["cost_total"] > 0
        assert "N KB" in weekly.deny_label("PreToolUse:Read hook error: big.md is 84 KB, read a part")
        assert weekly.first_word('cd "C:/a b" && rg foo') == "rg"
        assert weekly.family("claude-haiku-4") == "haiku" and weekly.family("gpt") == "other"
        md = weekly.render([a, b], {"files_scanned": 2, "placeholder_prices": True})
        assert "## 9. Hook denials" in md and "| Lever |" in md
        print("test_weekly: all checks passed")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
