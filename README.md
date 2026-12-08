# token-sherpa

**A guide that carries the load and knows the route.** Hooks, a routing map, agents and measurement scripts
that cut what Claude Code spends on the wrong model, on searching, and on reading whole files, without
getting in the owner's way.

Built and used by one person running about ten live projects through Claude Code (desktop app, Windows) with
four model tiers. Every number below comes from that setup's own transcripts. Your numbers will differ: the
kit includes the scripts to measure yours first.

```
token-sherpa/
  hooks/        8 guard and map hooks + shared lib + config     (run in place)
  tools/routing mine_streaks.py, catalog.py                     (run in place)
  tools/measure weekly, usage, sub, startup, startparts, chain, launches (run in place)
  agents/       builder, executor, mechanic, reviewer           -> ~/.claude/agents/
  skills/       translate-last                                  -> ~/.claude/skills/
  templates/    MAP.template.md
  examples/     settings.hooks.example.json
  tests/        test_routing.py, test_weekly.py
  docs/         ROUTING.md, GUARDS.md, MEASURE.md, LOOP.md
```

## The problem

Weekly plan usage was at 79% (66% on the top model) mid-week with days left. Instead of guessing, one long
working day went into measuring seven days of local transcripts. What turned up:

| Finding | Measured |
|---|---|
| Instruction files (the CLAUDE.md chain) | 1.5K-6.9K tokens per environment. **Not** the problem. |
| Fixed load on every call, every subagent included | **~60K tokens** (tool schemas, app-injected tools, system prompt, deferred tool names, skills and agent listings, MCP instructions; the split is estimated) |
| Orientation reads | Sessions grew from ~90-103K at call 1 to ~125-154K by call 10, mostly by reading whole state and log files at start (a 1.2 MB decision log, its 125 KB index). 117 whole reads of text files over 40 KB in a week. |
| Model routing | **742 subagent launches with an explicit `model=opus` in 7 days.** In each environment 50-80% of launches ran on Opus or inherited the parent's model, a large share read-only by their own brief. Sonnet-defined role agents were overridden to Opus by the caller up to 84 times. |
| Getting lost | **~4,600 file-search calls a week** across 8 environments (5-10% of all tool calls). Worst 10% of sessions: 6-15 searches in a row before reading anything; one environment hit 38. |
| A map already existed | in fragments ("Truth map", "Where things live", decision indexes, page maps, registries), mapping truth files but not the things the owner names in conversation, never growing, never passed to subagents. |
| Rules without enforcement | "Sonnet for read-only" was written in some places and enforced nowhere. Agents edited protected instruction files through `python`/`sed`, which Edit-based permission rules never see. |

Full table with how each number was produced: [docs/MEASURE.md](docs/MEASURE.md).

## The cost model

Everything in this kit follows from four facts.

1. **Every call re-sends the whole context.** Cost is roughly *context per call x number of calls*. A 150K
   session doing 100 calls reads 15M tokens of cache.
2. **Cache reads cost about 0.1x of input; cache writes 1.25-2x.** Warm long sessions are cheap per call. An
   idle session past its cache lifetime pays a full write on the next message.
3. **A subagent starts from the fixed load** (~72K in the author's setup) before it reads anything. Ten
   "quick" subagents are 720K before any work; on the wrong tier, at a higher price per token.
4. **A permission dialog is cheaper than a chat question.** A hook that returns `ask` pauses the model on its
   tool call; the click releases it and no model call is spent. A chat question ("are you sure?") ends the
   turn, and your "yes" starts a new turn that re-reads the entire context. A hard `deny` costs a turn too,
   so it must carry the exact recipe for the right call.

So: cut the calls (searching, wrong-tier subagents) and cut the context that rides them (whole-file reads).

## What is in the kit

| Piece | What it does |
|---|---|
| `spawn_model_guard.py` | Build tier (Opus) only for whitelisted builder/role agents; a top-tier subagent the owner did not ask for gets a one-click `ask`; new sessions must set their model. Reminds the caller to pass MAP.md to subagents. |
| `owner_intent.py` | When the owner's own message names a model, that model passes for that turn. The owner's word beats the guard. |
| `read_size_guard.py` | Append-only logs over 40 KB are never read whole (hard deny, 400-line cap); other big text files get a one-time speed bump. |
| `bash_log_guard.py` | The same log rule for `cat`, `Get-Content`, `python` and friends in the shell. |
| `instruction_bash_guard.py` | A shell command that writes to CLAUDE.md, CLAUDE.local.md, `.claude/rules/` or a profile asks first. |
| `search_streak.py` | 3 searches in a row with nothing read: a reminder to check MAP.md. 6: a stop. Main session only. |
| `check_map.py` | At session start, reports broken MAP paths, an oversized map, stale catalogs. Silent when clean. |
| `map_register.py` | A file written in a folder no MAP row covers: one reminder per folder per session. |
| `routing_lib.py`, `bump_state.py`, `sherpa_config.py` | Shared helpers and the one config file. |
| `mine_streaks.py` | From transcripts: the owner's words before each search streak, and the file finally read. Seeds a MAP. |
| `catalog.py` | Builds `CATALOG.md` for an asset folder (path, status from path, size, prompt/round from run logs). |
| `tools/measure/*` | Usage by model, project, session; start-up cost; instruction chain size; subagent launches by type and model. |
| `agents/*` | `builder` (Opus), `executor` (Sonnet), `reviewer` (Sonnet, read-only), `mechanic` (Haiku). |
| `skills/translate-last` | `/translate-last [language]`: translates the previous reply without re-summarising it. |

## Install

Requirements: Python 3.9+ on the PATH, Claude Code with hooks. No dependencies.

```bash
git clone https://github.com/gilrotem/token-sherpa.git
cd token-sherpa

# 1. Run the tests first (they never touch ~/.claude)
python tests/test_routing.py          # expect: 0 failed
python tests/test_weekly.py

# 2. Agents and the skill are copied (Claude Code loads them only from ~/.claude)
mkdir -p ~/.claude/agents ~/.claude/skills
cp agents/*.md ~/.claude/agents/              # skip any you already have under the same name
cp -r skills/translate-last ~/.claude/skills/
```

Hooks and tools are **not** copied: settings.json points at this clone, so the clone is the one copy that
runs and `git pull` is the upgrade. (A copied hook drifts from the repo the first time either side is fixed.)
Keep the clone where it is; moving it means updating the paths in settings.json.

3. **Merge** `examples/settings.hooks.example.json` into `~/.claude/settings.json`. Do not overwrite: append
   each hook entry to the matching event array you already have, and replace `/path/to/token-sherpa` with
   the absolute path of your clone.
   - On macOS/Linux, if `python` is not on your PATH, change `python` to `python3` in the commands.
   - Older Claude Code versions name the subagent tool `Task`; the matcher already includes both.
4. **Configure** in your private file `~/.claude/token-sherpa.json` (outside the repo, so names and paths
   never enter it; another path via `TOKEN_SHERPA_CONFIG`). Keys are the names below without the
   `TOKEN_SHERPA_` prefix; a list may be a JSON array. An environment variable of the full name wins over the
   file. Example: `{"OWNER": "Dana", "OPUS_OK": ["my-role"], "SKIP_DIRS": ["moodboards"]}`

   | Variable | Default | Meaning |
   |---|---|---|
   | `TOKEN_SHERPA_OWNER` | `the owner` | how hook messages refer to you |
   | `TOKEN_SHERPA_TOP_MODEL` | `fable` | the top tier, asked before a subagent uses it. `fable` is the top tier in the author's setup; if your top tier is Opus, set `opus` here |
   | `TOKEN_SHERPA_BUILD_MODEL` | `opus` | the build tier, whitelisted agents only (set to `sonnet` if Opus is your top tier) |
   | `TOKEN_SHERPA_READ_MODEL` / `_MECH_MODEL` | `sonnet` / `haiku` | named in the guidance text |
   | `TOKEN_SHERPA_OPUS_OK` | (empty) | extra agent types allowed on the build tier; `=a,b` replaces the defaults |
   | `TOKEN_SHERPA_MODEL_ALIASES` | (empty) | other ways you write a model name, e.g. in another script: `fable:<alias>,opus:<alias>` |
   | `TOKEN_SHERPA_STATE` | `~/.claude/hooks/state` | per-session hook state |
   | `TOKEN_SHERPA_MAP_IGNORE` | (empty) | extra folder-name substrings `map_register` ignores |
   | `TOKEN_SHERPA_SKIP_DIRS` | (empty) | extra folder names `check_map` and `catalog.py` never walk into |
   | `TOKEN_SHERPA_READ_SKIP` | (empty) | basenames `read_size_guard` leaves to another guard |
   | `TOKEN_SHERPA_READ_SKIP_PLUGIN` | (empty) | with it, `READ_SKIP` applies only in projects that enable this plugin |
   | `TOKEN_SHERPA_PRICES_JSON` | (placeholders) | path to a prices file for `weekly.py` cost columns |
   | `CLAUDE_CODE_SUBAGENT_MODEL` | `sonnet` | (settings.json `env`) what a subagent runs on when nobody sets a model |

5. **Write the habit** in your global `~/.claude/CLAUDE.md`. Hooks enforce; CLAUDE.md states the habit. A
   starting point:

   ```markdown
   Execution runs in subagents with an explicit model: Opus for code and builds (subagent_type builder);
   Sonnet for audits, reviews, inventories, research and any read-only task, whatever its length; Haiku for
   mechanical file work. At most three at a time; hand each only the files its task needs.

   Finding things: each project has MAP.md at its root. Look there before searching. Pass MAP.md's path and
   the rows that matter to any subagent that has to find something. A location miss is the one case where
   asking is the default (after two searches); then add the row.
   ```

**Adding role or persona agents.** If you have agents that genuinely build or create (a developer, a
designer, a named copywriter persona, a plugin's developer agent), add their `subagent_type` to
`TOKEN_SHERPA_OPUS_OK` (namespaced plugin agents as `plugin:agent`). Define read-only roles (auditor,
analyst) with `model: sonnet` in their frontmatter and leave them off the list: the guard then denies a caller
that tries to override them to Opus.

**A `/<lang>` shortcut.** Copy `skills/translate-last` to `skills/<lang>` (for example `skills/de`), set
`name: de`, and replace `$ARGUMENTS` with the language. Typing `/de` then translates the last reply. It is
user-invoked only (`disable-model-invocation: true`), so it costs nothing in the model's skill listing. It
exists because long English contexts make sessions drift into English, and "write it in X" is read as
"explain again"; "translate" works.

## The routing map

One `MAP.md` per working root, loaded by `@MAP.md` from the project's CLAUDE.md:

```markdown
| Owner says | Path | Read / status |
|---|---|---|
| status / where are we | `STATUS.md` | Read whole (small) |
| decisions / why did we / D-NNN | `spec/DECISIONS.md` | Append-only: grep -n the ID, Read offset/limit |
| assets / approved images | `brand/CATALOG.md` | Grep by status before opening any image |
| client answers | `spec/client-answers/` | Newest dated file |
```

- **Format:** three columns; column 1 in the owner's own words (every language they use); paths in
  backticks, relative; folders end with `/`; `MAP.md` + `MAP.local.md` at most 8,192 bytes.
- **`MAP.local.md`** (gitignored, imported from `CLAUDE.local.md`) holds private paths, sibling folders and
  gitignored media, so shared repos never leak them.
- **Rules:** look in MAP before searching; whoever creates a new recurring kind of thing registers it; a
  location miss is asked (after two searches), then registered; briefs to subagents name the MAP; MAP is a
  data file (places, aliases, read recipes; never state, numbers or instructions) and changes without
  approval.
- **Rollout:** mine your real misses (`mine_streaks.py`), move the router fragment you already have out of
  CLAUDE.md into MAP.md, add rows for indexes, asset folders and recurring misses, split private rows into
  MAP.local.md, run `check_map.py`. About ten minutes a project. Migrate dormant projects when next opened.
- **Not built, on purpose:** decision-ID injection, vector search, catalog runs from hooks, scripts that edit
  MAP.md, hard blocks on subagents without a map, bulk migration, scheduled background runs.

Template: [templates/MAP.template.md](templates/MAP.template.md). In depth: [docs/ROUTING.md](docs/ROUTING.md).

## Guard principles

1. **Speed bumps against drift, never walls against the owner.** Guards enforce defaults and catch the agent
   drifting. Your explicit instruction wins: name a model in your message and it passes for that turn. A
   guard that blocked the owner's own explicit request cost more than it guarded, because the workaround
   was a new session that reloads everything.
2. **Ask with a button.** `ask` (a permission dialog) costs no model call; a chat question costs a full
   turn. Use `ask` where judgement is the owner's.
3. **Hard deny only for the irreversible or the always-wrong**, and every deny carries the recipe for the
   right call (`grep -n` the ID, then `Read` with offset/limit; `subagent_type builder` for code).
4. **A rule that is not enforced is a wish.** Must-hold rules go in hooks; CLAUDE.md keeps habits.
5. **Fail open.** Any error in a hook lets the call through. A broken guard must never stop work.

Every hook's decision table: [docs/GUARDS.md](docs/GUARDS.md).

## Measure before and after

```bash
python tools/measure/usage.py --days 7            # tokens by day x model, main vs subagent, project, session
python tools/measure/startup.py                   # context at call 1 and call 10, files read at start
python tools/measure/startparts.py                # what the fixed start-up load is made of
python tools/measure/chain.py ~/code/my-project   # CLAUDE.md chain + @imports size
python tools/measure/launches.py                  # subagent launches by type x model, search share
python tools/routing/mine_streaks.py --days 14    # search streaks: owner's words -> file finally read
```

All read-only and local. Take a 7-day baseline, install, work normally for a week, run again. Targets the
author set for the map: search calls per session -40%, long streaks -70%, false denies under 5%, start-up
cost at most +1.5K tokens per project. Those "after" numbers were not in at the time of publishing: treat
them as targets, not results. [docs/MEASURE.md](docs/MEASURE.md).

## The plan -> build -> judge loop

The top tier plans and judges; the build tier builds; the read tier pre-audits. What keeps the quality:

- a **gold reference slice**: the top tier builds the first section itself, because builders imitate an
  example better than they follow a spec;
- **`DEVIATIONS.md`**: every micro-decision the builder improvised, so the judge reads decisions instead of
  code;
- builders stop only on **blocking** gaps;
- judging in a **fresh session on a 12-18K-token evidence pack** (split acceptance list, deterministic checks,
  a Sonnet pre-audit of the machine-checkable items only, 4-6 cropped screenshots, a computed-style extract,
  the deviations, flagged code hunks only), **per milestone**, not per task.

Details and a six-line acceptance list: [docs/LOOP.md](docs/LOOP.md).

## Other changes that paid off (not code)

- Moved the reviewer agent from Opus to Sonnet; set effort to medium for top and build tiers; moved a
  scheduled task to Sonnet; turned off an unused account-level connector (each loads in every project).
- Archived finished sessions in reviewed batches.
- Kept long sessions with a high auto-compact threshold on purpose (they start at 40-90K and carry real
  working context); measured everything else instead.

## Credits

- **Nate Herk**, ["Unfortunately, Never Hitting Your Claude Limit is Too Easy"](https://youtu.be/H2nWsau3ItE):
  the push to route models by task, restrain subagents, and watch the cache. His
  [nateherkai/claude-code-mods](https://github.com/nateherkai/claude-code-mods) repo provides **Cache
  Keeper**, which the author installed after a code read (status-line cache age and cold-restart cost;
  keep-warm left off). token-sherpa does not include or duplicate it; install it from his repo.
- **Gemini** gave second opinions on every major step, in rounds: first blind, then with the real
  environment facts. With the facts it retracted three wrong assumptions and found real holes (an escape
  hatch in the whitelist, a limit bypass in the read guard, shell bypasses, map bloat). Lesson: a second
  opinion without your facts is confidently wrong.

## Limitations

- **Fail-open hooks.** Any error lets the call through. That is deliberate, and it means a guard can be
  silently inactive; run the tests after every change.
- **Heuristics.** Search detection, shell parsing and the "can write" check in `instruction_bash_guard` are
  pattern-based. They will miss some shapes (an unusual way to dump a log) and occasionally bump a
  legitimate one. The model-name match is a substring check (`opus` matches `claude-opus-...`).
- **Windows-first.** Developed and run daily on Windows (Git Bash and PowerShell), with UTF-8 stdin and
  non-ASCII paths tested. The code is portable and the tests pass on any OS with Python 3.9+, but macOS and
  Linux have seen far less real use.
- **Claude Code internals change.** Payload fields (`agent_id`), tool names (`Agent`/`Task`), the desktop
  app's `start_session` tool, and transcript attachment types are what was observed at the time of writing.
  The measurement scripts read undocumented transcript fields.
- **Numbers are one owner's.** Measured on one person's ten projects over one week; the fixed-load split is
  an estimate; the map's "after" targets were not yet measured at publishing.

## Every file

| File | Purpose |
|---|---|
| `hooks/sherpa_config.py` | Owner name, model tiers, build-tier whitelist, state folder; all overridable by env |
| `hooks/routing_lib.py` | MAP resolution and parsing, protected-log names, search detection, shell splitting |
| `hooks/bump_state.py` | "first time this session" keys for the speed bumps |
| `hooks/spawn_model_guard.py` | PreToolUse Agent/Task/start_session: tier routing and MAP reminder |
| `hooks/owner_intent.py` | UserPromptSubmit: the owner named a model this turn |
| `hooks/read_size_guard.py` | PreToolUse Read: log hard cap, big-file speed bump |
| `hooks/bash_log_guard.py` | PreToolUse Bash/PowerShell: narrow reads of big logs only |
| `hooks/instruction_bash_guard.py` | PreToolUse Bash/PowerShell: ask before shell writes to instruction files |
| `hooks/search_streak.py` | Pre/PostToolUse + UserPromptSubmit: search-streak reminder and stop |
| `hooks/check_map.py` | SessionStart + CLI: broken paths, size cap, stale catalogs |
| `hooks/map_register.py` | PostToolUse Write: unmapped-folder reminder |
| `tools/routing/mine_streaks.py` | Search streaks from transcripts; stale MAP rows |
| `tools/routing/catalog.py` | CATALOG.md for an asset folder; `--check` |
| `tools/measure/usage.py` | Tokens by day, model, main/sub, project, session; context histogram |
| `tools/measure/sub.py` | Per-subagent cost inside one session |
| `tools/measure/startup.py` | Context at call 1 and 10; early reads |
| `tools/measure/startparts.py` | Composition of the start-up load |
| `tools/measure/chain.py` | CLAUDE.md chain + imports + rules, token estimate |
| `tools/measure/launches.py` | Subagent launches by type x model; search share of tool calls |
| `tools/measure/_groups.py` | `--group` helper for the measurement scripts |
| `agents/builder.md` | Opus builder: one task, evidence, no widening |
| `agents/executor.md` | Sonnet executor for defined non-design tasks |
| `agents/reviewer.md` | Sonnet read-only reviewer |
| `agents/mechanic.md` | Haiku mechanical file work |
| `skills/translate-last/SKILL.md` | `/translate-last [language]` |
| `templates/MAP.template.md` | Starting MAP.md |
| `examples/settings.hooks.example.json` | Hook registration and env to merge into settings.json |
| `tests/test_routing.py` | 103 checks driving every hook with synthetic payloads |
| `docs/ROUTING.md` | The map system in depth |
| `docs/GUARDS.md` | Each hook's behaviour table |
| `docs/MEASURE.md` | Measuring from transcripts; the findings and how each was produced |
| `docs/LOOP.md` | Plan -> build -> judge, evidence pack, DEVIATIONS.md, acceptance list |

## License

MIT. See [LICENSE](LICENSE).
