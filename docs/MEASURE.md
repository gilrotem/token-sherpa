# Measuring from your own transcripts

Measure before changing anything, and again a week after. Claude Code writes every session to
`~/.claude/projects/<folder>/<session-id>.jsonl` (subagents under `<session-id>/subagents/`). Every
assistant message carries a `usage` block: `input_tokens`, `cache_creation_input_tokens`,
`cache_read_input_tokens`, `output_tokens`. Everything below is read from those files, locally. No script
here sends anything anywhere.

Two traps the scripts already handle: one API call can be written as several transcript lines, so calls are
de-duplicated by (message id, request id); and `<synthetic>` messages are not real calls.

## The cost model

- Every call re-sends the whole context. Cost is roughly **context per call x number of calls**. A 150K
  session doing 100 calls reads 15M tokens of cache.
- Cache reads are billed at about 0.1x of input; cache writes at 1.25x-2x. Long sessions are cheap per call
  while warm; an idle session past its cache lifetime pays a full write on the next message.
- A subagent starts from the fixed load (in the author's setup ~72K: system prompt, tools, skills listing,
  instruction files) before it reads anything. Ten "quick" subagents are 720K before any work.
- An orchestrator that wakes on every child's report re-reads its own context once per wake-up.

So there are two levers: fewer calls, and less context riding each call.

## The scripts

| Script | Question it answers |
|---|---|
| `tools/measure/usage.py [--days 7] [--json out.json]` | Where did the tokens go? By day x model, main vs subagent x model, by project, by session, and a histogram of context size per call. |
| `tools/measure/sub.py <session-folder>` | In one session, which subagents cost most? Total context read, calls, average and peak context, model, first line of the brief. |
| `tools/measure/startup.py [--group name=substr]` | What does a session cost before it does anything? Median context at call 1 and call 10, and which files sessions read in their first 15 calls. |
| `tools/measure/startparts.py [--group name=substr]` | What is in that start-up load? SessionStart hook output, deferred tool names, skills listing, agent listing, MCP instructions, first message. |
| `tools/measure/chain.py <folder>` | How big is the CLAUDE.md chain (plus `@imports` and rules) a folder loads? |
| `tools/measure/launches.py [--group name=substr]` | Which subagent types run on which explicit model? How many tool calls are file searches? |
| `tools/routing/mine_streaks.py [--project p] [--map dir]` | Which searches ended where? The owner's words before each streak of 3+ searches and the file finally read; stale MAP rows. |

`--group name=substring` merges transcript folders (Claude Code names them after the cwd with separators
replaced by `-`). Without it, each folder is its own group.

## What the author found (one owner, ~10 live projects, 7 days)

Measured from transcripts with the scripts above or one-off tallies they reproduce (`launches.py` was
written for this kit from the author's ad-hoc tally), except rows marked estimate.

| Finding | Number | Reproduce with |
|---|---|---|
| CLAUDE.md chains per environment | 1.5K-6.9K tokens (not the problem) | `chain.py` |
| Fixed load riding every call, subagents included | ~60K tokens | `startparts.py` + `/context`; split below is estimated |
| ...built-in tool schemas | ~18K | estimate |
| ...app-injected tools (browser, artifacts, session tools) | ~24K | estimate |
| ...system prompt | ~10K | estimate |
| ...deferred tool names (account-level connectors) | ~8-9K | `startparts.py` |
| ...skills listing / agent listing / MCP instructions | ~8K / ~2K / ~2-3K | `startparts.py` |
| Context growth, call 1 to call 10 | ~90-103K to ~125-154K | `startup.py` |
| Whole reads of text files over 40 KB | 117 in a week | `startup.py` + transcript tally |
| Subagent launches with explicit `model=opus` | 742 in 7 days | `launches.py` |
| Launches on Opus or inheriting the parent, per environment | 50-80% | `launches.py` |
| Sonnet-defined role agents overridden to Opus by the caller | up to 84 | `launches.py` |
| File-search calls | ~4,600 a week across 8 environments (5-10% of all tool calls) | `launches.py` |
| Worst 10% of sessions | 6-15 searches in a row before a read (one environment: 38) | `mine_streaks.py` |

Token counts from character lengths are estimates (ASCII ~3.5-4 chars/token, other scripts ~1.6). Usage
blocks are exact.

## Before and after

1. Pick a 7-day window. Run `usage.py`, `startup.py`, `launches.py` and `mine_streaks.py`; save the output.
2. Install the kit (or one piece of it). Note the date.
3. After 7 days of normal work, run the same scripts on the new window.
4. Compare: explicit build-tier launches by type, searches per session, streak count, call-10 context,
   and the hook denies (grep the transcripts for `permissionDecisionReason` text to count false denies).

Change one thing at a time where you can; a week of different work moves every number.

## Other things worth checking

- `/context` in a session shows the live split of the fixed load.
- Connectors enabled at account level load in every project; turn off the ones you do not use.
- A user-invoked skill (`disable-model-invocation: true`) is not in the model's listing, so it has no
  fixed cost. `skills/translate-last` is built that way.
