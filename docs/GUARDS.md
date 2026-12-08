# Guards: what each hook does

All hooks are Python 3.9+ stdlib, read the hook payload from stdin as UTF-8 (Windows-safe), and **fail
open**: any parse error, missing file or unexpected payload exits 0 with no output, so the tool call goes
through. Per-session state lives in `~/.claude/hooks/state/` (override with `TOKEN_SHERPA_STATE`); bump keys
older than three days are cleaned up automatically.

Names used below come from `hooks/sherpa_config.py`: TOP = the top model (`fable` by default).

## Principles

1. **Speed bumps against drift, never walls against the owner.** A guard enforces defaults and catches
   silent drift by the agent. An explicit instruction from the owner wins.
2. **Ask with a button, not with a chat question.** A hook returning `ask` pauses the model on its tool
   call; the click releases it with no extra model call. A chat question ends the turn, and the "yes" starts
   a new turn that re-reads the whole context. A hard `deny` also costs a turn (the model reads the reason
   and replies), so it must carry the exact recipe for the right call.
3. **Hard deny only for what is irreversible or always wrong.** Reading a 1 MB append-only log whole is
   always wrong; a big state file is sometimes right, so it gets a one-time bump.
4. **Measure before you guard.** Every guard here answers a number from the transcripts (see
   [MEASURE.md](MEASURE.md)).

The author learned principle 1 the hard way: a guard that blocked the owner's own explicit request (a
top-tier QA subagent asked for by name) cost more than it saved. The top tier therefore asks with a button and
never denies.

## spawn_model_guard.py

Event: PreToolUse, matcher `Agent|Task|mcp__ccd_session__start_session`.

The rule it serves: the model is chosen per task, by the task's complexity, the capability it needs, the
quality it must reach and efficiency. No model is tied to a role, and the model the owner picks for a session
serves that session only. A mechanism can force the choice to be made; it cannot judge whether it fits.

| Call | Decision |
|---|---|
| Agent without `model` | `deny`: name the model in the call, chosen for this task (an agent file's default is a starting point, not the choice) |
| Agent with `model` containing TOP | `ask`, always: the session's own model, or the owner naming a model for the session, opens nothing for sub-tasks |
| Agent with any other explicit `model` | allow |
| Allowed Agent from the main session, a MAP.md resolves from cwd, prompt does not mention MAP.md, and type is Explore or the prompt names no path | allow + one line of `additionalContext`: pass MAP.md's path and rows |
| start_session (desktop app) with fresh context and no `model` | `deny`: set the model explicitly |
| start_session naming TOP | `ask` |
| start_session fork, cloud, offer or proposal start | allow |

History: in the author's week, 742 subagent launches passed an explicit `model=opus`; 50-80% of launches per
environment ran on Opus or inherited the parent's model, a large share read-only by their own brief. The first
version answered that with a fixed role table (a whitelist of agent types allowed the build tier, and a
UserPromptSubmit hook, `owner_intent.py`, that let a model the owner named in the session pass for its
sub-tasks). Both were removed on 2026-12-08: a role table decides the model before the task is read, and the
owner's choice of a session model is not a choice for every sub-task. What remains is the forced, explicit
choice per call, and the ask before the top tier.

## context_limit.py

Events: UserPromptSubmit and Stop. The context is the latest main-thread call's input + cache write + cache
read, read from the end of the session's transcript (`routing_lib.context_tokens`).

| State | Decision |
|---|---|
| context < SOFT | silent |
| prompt, context >= SOFT | one line of `additionalContext`: take no new task; finish, record state at its sources, start the next session for open work, say this one can be archived |
| prompt, context >= HARD | the same, stronger; `spawn_model_guard` denies new subagents (start_session stays open: it is the hand-over) |
| Stop, context >= HARD | `block` once per session with the close-out recipe; never on `stop_hook_active`, never twice |

The owner's prompt is never blocked. What a hook cannot do: end or archive a session, prevent auto-compaction,
or check that what was recorded is complete. Those stay written rules.

## read_size_guard.py

Event: PreToolUse, matcher `Read`.

| File | Read | Decision |
|---|---|---|
| any, up to 40,000 bytes | any | allow |
| append-only log over 40 KB (`DECISIONS.md`, `DECISIONS-INDEX.md`, `CHANGELOG.md`, `LEDGER.md`, `ROADMAP-ARCHIVE.md`, `*-LOG.md`, `*.log`, `*.jsonl`) | no `limit`, or `limit` > 400 | `deny` every time, subagents too, with the grep -n / offset recipe |
| same | `limit` <= 400 (with or without offset) | allow |
| other text file over 40 KB (`.md .txt .jsonl .log .csv .tsv .ndjson`) | no offset and no limit, first time this session | `deny` once with the recipe |
| same | sent again | allow |
| same | with offset or limit | allow |
| non-text file | any | allow |
| basename listed in `TOKEN_SHERPA_READ_SKIP` | any | allow (another guard owns it) |

Economics: the bump costs one extra call at cache-read price (about 15K input-equivalent on a 150K context).
A 31K-token file read whole rides every later call of the session.

## bash_log_guard.py

Event: PreToolUse, matcher `Bash|PowerShell`. The shell half of the log rule: when a command names a protected
log that exists and is over 40 KB, the segment that names it must be a narrow read.

| Command shape | Decision |
|---|---|
| `grep`/`rg`/`Select-String`/`findstr` with a real pattern | allow |
| `grep ''`, `grep '.*'` and other empty patterns | deny |
| `sed -n 'A,Bp'` with B-A <= 400, `sed -n '/re/p'`, `sed -i` | allow |
| `sed` without `-n`, or a range over 400 lines | deny (unless narrowed later in the pipe) |
| `head`/`tail` with no count or `-n N` <= 400 | allow |
| `tail -n +N`, `head -n 5000` | deny |
| `Get-Content`/`gc` with `-TotalCount`/`-Head`/`-First`/`-Tail`/`-Last` <= 400 | allow |
| `cat`, `type`, `less`, `awk`, `nl`, `bat`, `Get-Content`, `python`/`node` naming the file | deny, unless a later pipe segment narrows (`grep`, `head`, `tail`, `wc`, `Select-Object -First`) |
| appends (`>>`, `>`), `git`, `ls`, `stat`, `cp`, `mv`, anything unrecognised | allow |
| a log under 40 KB, or a path that does not exist | allow |

## instruction_bash_guard.py

Event: PreToolUse, matcher `Bash|PowerShell`. Permission rules on `Edit(**/CLAUDE.md)` only see the Edit tool;
an agent that applies a change through `python` or `sed` slips past them.

| Command | Decision |
|---|---|
| names `CLAUDE.md`, `CLAUDE.local.md`, a `/.claude/rules/` path or a `/.claude/profiles/*.md`, and can write (redirect, `sed -i`, `tee`, `cp`/`mv`/`rm`, `Set-Content`, `Out-File`, a script opening a file for writing, `git checkout`/`restore`) | `ask` |
| names one but only reads (`cat`, `grep`, `head`, `git diff/log/show/add/commit`), or redirects only to `/dev/null` | allow |
| names none | allow |

Pair it with `"permissions": {"ask": ["Edit(**/CLAUDE.md)", "Edit(**/CLAUDE.local.md)", "Edit(**/.claude/rules/**)"]}`
in settings if you want instruction files to change only with your approval.

## search_streak.py

Events: PreToolUse `Glob|Grep|Bash|PowerShell` counts; PostToolUse `Read|Edit|Write` and UserPromptSubmit
reset.

| Situation | Decision |
|---|---|
| searches 1-2 in a row | silent |
| 3-5 in a row with nothing read | allow + `additionalContext`: check MAP.md or ask the owner |
| 6 and over | `deny` with the same text |
| any Read/Edit/Write, or any owner prompt | count back to 0 |
| calls from subagents (`agent_id` in the payload) | not counted, never reset |

Counted: Glob and Grep, and shell commands whose pipeline head is `find`, `ls`, `dir`, `tree`, `rg`, `grep`,
`Get-ChildItem`, `gci` or `Select-String`. One command counts once however many searches it holds. Not
counted: a path that is a single existing file, a path inside a code tree (`src/`, `app/`, `components/`,
`lib/`, `node_modules/`, `wp-content/themes|plugins/`), `grep` on a named file (the ID recipe), grep at the
tail of a pipe (`git log | grep fix`), anything with `ssh` or `wp`.

## check_map.py

Event: SessionStart (also a CLI: `python check_map.py [dir]`). Silent when the map is clean or there is no
map. Otherwise up to six short lines: `MAP broken: <path>` (first six plus a count), `MAP over 8KB (<n>B)`,
`Stale catalog: <dir>/CATALOG.md (<n> newer images)`. Skipped when `CHECK_MAP_DONE=1` (a project boot
script already ran it).

## map_register.py

Event: PostToolUse, matcher `Write`. A file written in a folder no MAP row covers gets one reminder per folder
per session: add a row only if this is a new recurring kind of thing the owner will ask for by name. Silent
when no map resolves, outside the map's root, at the root itself, and in `src`, `app`, `components`, `lib`,
`tests`, `tmp`, `build`, `dist`, `.claude`, `verify`, `node_modules`, any folder name containing `scratch`,
and substrings from `TOKEN_SHERPA_MAP_IGNORE`. Honours `MAP.local.md`.

## Testing a hook by hand

```bash
echo '{"tool_name":"Agent","session_id":"t1","cwd":".","tool_input":{"subagent_type":"Explore","model":"opus","prompt":"find x"}}' \
  | python /path/to/token-sherpa/hooks/spawn_model_guard.py
```
