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
- Cache reads are billed at 0.025-0.1x of input by model (0.05x on Opus 5.5 and Sonnet 5.5); cache writes at 1.25x-2x. Long sessions are cheap per call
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
| `tools/measure/weekly.py --a d1:d2 --b d2:d3` | Did harness efficiency move week over week? Normalised metrics, each with the lever it reflects. See below. |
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
| Whole reads of text files over 40 KB | 26 in a week | `startup.py` + transcript tally |
| Subagent launches with explicit `model=opus` | 148 of 229 in 7 days | `launches.py` |
| Launches on Opus or inheriting the parent | 69% | `launches.py` |
| Sonnet-defined role agents overridden to Opus by the caller | 8 (35 the week before) | `launches.py` |
| File-search calls | 2,866 a week (12.5% of all tool calls) | `weekly.py` |
| Runs of 6+ searches before a read, main sessions | 11 in a week, the longest 17 | transcript tally |

Token counts from character lengths are estimates (ASCII ~3.5-4 chars/token, other scripts ~1.6). Usage
blocks are exact.

**Corrected 2026-12-15.** The first version of this table said 742, 117, 84 and ~4,600. Those tallies picked files by
modification date and then counted every call ever written in them. The numbers above count each call by its own
timestamp, on one computer.

## Results: three periods

One computer. Before: 2026-11-27 to 12-03. Kit on: 12-05 to 12-10 12:49. Most hooks off: from then to 12-14.
Dollars are API list prices, used only to compare.

| Metric | Before | Kit on | Most hooks off |
|---|---|---|---|
| Cost per owner message | $2.91 | $1.27 | $2.27 |
| ...without the largest project | $2.35 | $1.42 | $1.60 |
| Model calls per owner message | 26 | 15 | 20 |
| Cost per call | $0.110 | $0.086 | $0.113 |
| Cost per call, main / subagent | $0.128 / $0.088 | $0.097 / $0.065 | $0.123 / $0.094 |
| Mean context per call, main / subagent | 245K / 186K | 215K / 143K | 277K / 164K |
| Subagent calls on Opus | 89% | 57% | 60% |
| Context at call 1 / call 10 (median) | 97K / 138K | 84K / 122K | 87K / 131K |
| Searches per main session | 6.3 | 4.4 | 5.2 |
| Runs of 6+ searches per 100 main sessions | 6.9 | 3.4 | 6.5 |
| Calls measured | 18,824 | 9,665 | 8,690 |

- **This does not show that the hooks caused the saving.** Effort was lowered and an unused connector removed on the
  install day, and the projects changed between periods. Outside the largest project most of the saving stayed after
  the hooks were removed, while the maps and the written rules remained.
- Cost per owner message was $2.87-3.44 in the three weeks before. Messages are counted by pattern, so approximately.
- Cost per call is a poor measure alone: it fell 23% between two of those weeks with no kit.
- Nothing here measures output quality. Commits per active hour did not rise with the kit.
- Targets: searches per session about -30% (target -40%, missed; sessions were also shorter); runs of 6+ searches, 11
  against 4, too few to tell; false denies not measured properly (the identical call was sent again after 7 of 55
  denies); start-up context fell 13K instead of growing, part of it the removed connector.
- Until 2026-12-08 the model guard enforced a role-to-model table: 45% of subagent calls ran on Opus. From then it
  only required a call to name some model: 83%, on about 1,000 calls, 42% of them from one project. After the guard was
  removed: 83% in the largest project, 16% in all the others.

## Before and after

1. Pick a 7-day window. Run `usage.py`, `startup.py`, `launches.py` and `mine_streaks.py`; save the output.
2. Install the kit (or one piece of it). Note the date.
3. After 7 days of normal work, run the same scripts on the new window.
4. Compare: explicit build-tier launches by type, searches per session, streak count, call-10 context,
   and the hook denies (grep the transcripts for `permissionDecisionReason` text to count false denies).

Change one thing at a time where you can; a week of different work moves every number.

## Week over week: `weekly.py`

One standing report that compares two windows (or the last N weeks) on normalised numbers only, because
workload can vary 30x from one day to the next. Raw totals appear only as context.

    python tools/measure/weekly.py --a 2026-11-27:2026-12-04 --b 2026-12-04:2026-12-11 [--group name=substr ...]
                                   [--json out.json] [--md out.md] [--tz +02:00] [--exclude substr ...]
    python tools/measure/weekly.py --weeks 2        # last N complete 7-day windows ending today

Dates are inclusive start, exclusive end, in the `--tz` offset (default: local time). A call belongs to a
window by its transcript timestamp, not by file date. Each table is `Metric | A | B | Δ | Lever`; Δ is a
percent change, or percentage points for shares. `--json` dumps every number.

| Section | Metric | Lever it reflects |
|---|---|---|
| 1 | calls, sessions (main; subagent runs), active days, calls per session | workload, turns per task |
| 2 | input, cache write, cache read, output per call (mean), main vs subagent | cache busting, context, verbosity |
| 3 | context per call (input + cache write + cache read): mean, median, p90 | fixed load + orientation reads |
| 4 | cache hit ratio = cache read / context | idle gaps, cache busting |
| 5 | cost per call, per session, total (price-weighted) | context x model tier |
| 6 | share of calls and of cost by model family, main vs subagent | routing rule |
| 7 | subagent share of calls and context, launches per session, launches by type x explicit model | delegation and routing rule |
| 8 | compaction events per 100 sessions | session length |
| 9 | hook denies per 1K tool calls, by reason; retries of the same tool within 3 calls of a deny | guard false positives |
| 10 | share of tool calls that search (Glob, Grep, shell `find`/`ls`/`grep`/`rg`) | MAP.md, search guard |
| 11 | median context of call 1 and call 10 of main sessions | fixed load, orientation reads |
| 12 | top 10 sessions and project groups by cost in the latest window | where to look next |
| 13 | share of calls over 150K and over 300K context | session length, compaction |

**Prices.** Cost uses the `PRICES` table at the top of `weekly.py` (USD per million tokens for input, cache
write, cache read and output, per model family matched as a substring of the model name). The shipped values
are placeholders: set your own, or point `TOKEN_SHERPA_PRICES_JSON` (or the config key `PRICES_JSON`) at a
JSON file with the same shape. Cache writes are split by lifetime: 5-minute writes at `cache_write`, 1-hour
writes (`ephemeral_1h_input_tokens`) at `cache_write_1h`, default 2x input. Keys starting with `_` are ignored.
Shares and ratios that do not involve cost are exact.

**Counting rules.** A hook deny is a tool result marked as an error that contains `hook error:`,
`permissionDecisionReason` or `blocking error`; its reason is the first 40 characters after the marker, with
digits replaced by `N`. A compaction is a `compact_boundary` system line, or a compact summary with no
boundary just before it. Subagent launches are `Agent`/`Task` calls in main transcripts.

**More than one computer.** Transcripts copied in from another machine are counted like local ones: after such a copy
the same two dates gave 35,489 calls instead of 18,824. Skip them with `--exclude <part of the folder name>`.

## Other things worth checking

- `/context` in a session shows the live split of the fixed load.
- Connectors enabled at account level load in every project; turn off the ones you do not use.
- A user-invoked skill (`disable-model-invocation: true`) is not in the model's listing, so it has no
  fixed cost. `skills/translate-last` is built that way.
