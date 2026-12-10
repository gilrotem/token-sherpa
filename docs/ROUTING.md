# The routing map in depth

The routing map answers one question for every session: *where is the thing the owner just named?* Without
it, a session searches. Each search is a full-context model call, and in the author's measurements the
worst 10% of sessions made 6-15 searches in a row before reading anything (one environment: 38). Smarter
models search harder, not smarter.

## What it is

- One `MAP.md` per working root (a project root; in a studio, one per client folder, never at the studio
  root). Loaded by a single `@MAP.md` line in the project's `CLAUDE.md`, so it is in context from call 1.
- An optional `MAP.local.md` next to it, gitignored, loaded by `@MAP.local.md` from `CLAUDE.local.md`. It
  holds private paths, sibling folders and gitignored media, so a repo shared with a client or a colleague
  never leaks them.
- Catalogs (`CATALOG.md`) for folders with many items (asset banks). MAP holds one row pointing at the
  catalog; the catalog is read on demand, never always loaded.

## Format

```markdown
# MAP — <project>
<!-- Data only: places, aliases, read recipes. No state, numbers or instructions. -->

| Owner says | Path | Read / status |
|---|---|---|
| status / where are we / state | `STATUS.md` | Read whole (small) |
| decisions / why did we / D-NNN | `spec/DECISIONS.md` | Append-only: grep -n the ID, then Read offset/limit |
| assets / approved images / heroes | `brand/CATALOG.md` | Grep by status/tag before opening any image |
| client answers / what they said | `spec/client-answers/` | Read the newest dated file |
| the build / site code | `build/` | Code tree |
```

Rules, all machine-checked by `check_map.py`:

- Exactly three columns. Column 1 is the words the owner actually uses, in every language they use,
  separated by ` / `. Column 2 holds the path(s) in backticks, relative to the MAP's folder. Column 3 says
  how to read it and where its status is recorded.
- Folders end with `/`; files do not. A folder row covers the folder and everything under it; a file row
  covers only that file.
- Tokens containing `<`, `>`, `{`, `}`, `NNN`, `YYYY` or `://` are placeholders and are not checked.
- A row pointing at `*/CATALOG.md` makes `check_map.py` compare image mtimes in that folder against the
  catalog and report it as stale when newer images exist.
- `MAP.md` + `MAP.local.md` together stay at or under 8,192 bytes. Fold rows into folder or catalog rows
  rather than growing past that.
- Data only. Never state ("we are on phase 3"), numbers, orders ("read X first") or instructions. That keeps
  MAP safe to change without the approval instruction files need, and safe in repos others commit to.

## How it finds MAP.md

From the session's cwd, walk up looking for `MAP.md`. Stop, without crossing, at a folder that holds `.git`
or `_template/`, or at the home folder. Working inside a subfolder still finds the project's map; a map in
an unrelated parent is never picked up.

## The rules that make it work

Put these in your global `CLAUDE.md` (short habit; the hooks enforce the parts that must hold):

1. **Look in MAP before searching.** A lookup MAP names is read directly, not delegated.
2. **Whoever creates, registers.** The session that creates a new *recurring kind* of thing (a new asset
   folder, a new stream of answers, a new canonical file) adds its row in the same step. `map_register.py`
   reminds it once per folder per session.
3. **A location miss is the one case where asking is the default.** After two searches, the main session
   asks the owner, then adds the row. Each miss is paid for once. (Subagents return "needs context"
   instead.)
4. **Briefs name the map.** A subagent brief that needs to find something carries MAP.md's path and the
   rows that matter. Explore agents do not load CLAUDE.md, so they never see the import.
   `spawn_model_guard.py` adds a one-line reminder when a brief does not.
5. **MAP is a data file.** It changes without approval; the `@MAP.md` line in CLAUDE.md is the instruction
   and goes through whatever approval your instruction files need.

## Rollout recipe (about 10 minutes per project)

1. Mine real misses: `python tools/routing/mine_streaks.py --project <name> --days 14`. It prints, per
   streak of 3+ searches, the owner's words before it and the file finally read.
2. Find the router that already exists. Most projects have one in fragments: a "Truth map" or "Where things
   live" section in CLAUDE.md, a decisions index, a page map, a registry. Cut that section out of CLAUDE.md
   and paste it into `MAP.md` in the three-column format. One router per project, grown from what exists,
   not a new competing file.
3. Add rows for existing indexes (decision index, page map, `runs.jsonl`, `manifest.json`), the top asset
   and deliverable folders, where people's answers land, and the recurring misses from step 1.
4. Move private paths, sibling folders and gitignored media into `MAP.local.md`; add it to `.gitignore`;
   add `@MAP.local.md` to `CLAUDE.local.md`.
5. Replace the removed CLAUDE.md section with `@MAP.md`.
6. Run `python /path/to/token-sherpa/hooks/check_map.py <project>`: no output means no broken paths and under 8 KB.
7. For asset folders: `python /path/to/token-sherpa/tools/routing/catalog.py <folder>` and point a row at the catalog.

Migrate dormant projects when they are next opened for real work, not in a bulk sweep: maps nobody uses go
stale.

## Acceptance (measure before and after, 7-day windows)

These are the targets the author set; the "after" numbers are not in yet at the time of writing.

| Test | Target |
|---|---|
| Search calls per main session (median and p90) | -40% |
| Sessions with a streak of 4+ searches without a read | -70% |
| `search_streak` reminders (6+ in a row) | in under 5% of sessions; zero inside code trees or single-file ID greps |
| Start-up cost of a migrated project | at most +1.5K tokens (offset by removing the old section) |
| Smoke tests | broken path reported; 8 KB cap reported; stale catalog reported; Explore reminder fires; `MAP.local.md` ignored by git |

`tools/measure/launches.py` counts searches per group; `tools/routing/mine_streaks.py` lists streaks;
`tests/test_routing.py` covers the smoke tests.

## Catalogs

`catalog.py <folder>` lists every image under the folder (skipping `verify/`, `.secrets`, `.git`,
`node_modules`) with: relative path, status read from the path (`approved`, `rejected`, `rejects`,
`drafts`, `archive`, `_archive` as a folder or file-name token, else `-`), size, and prompt / round from any
`runs.jsonl` or `manifest.json` in the tree, matched by file name. The caption column is left empty: v1 makes
no model calls. Writes atomically. `--check` exits 1 when the catalog is stale.

Status is read where each project already records it. The kit does not move files to express status.

## What not to build

Each of these was considered and rejected; the reasons still hold.

- **Decision-ID injection** (a UserPromptSubmit hook that looks up `D-014` and injects the entry). MAP plus
  the decision index plus the exempted single-file grep already covers it, with no per-project regex.
- **Vector or semantic search** for routing. Plain MAP + catalogs + indexes first; revisit only if they
  measurably fail.
- **Catalog runs from hooks.** A vision call from a hook adds hidden latency and unattended spend.
  Detecting staleness at session start is enough.
- **Scripts that edit MAP.md.** `mine_streaks.py` prints a report; a person or a session decides the rows.
- **Hard blocks on subagent spawns that omit the map.** A context line only: blocking breaks legitimate
  code and test delegations.
- **Bulk migration** of dormant projects, and **any scheduled background run**: someone has to read the
  output, so run the audit on demand.
