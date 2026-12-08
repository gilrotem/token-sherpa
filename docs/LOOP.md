# Plan, build, judge: the loop

Each step runs on a model chosen for that step (its complexity, the capability it needs, the quality it must
reach, efficiency); no step is tied to a model. That leaves one question: how do you keep the planner's
quality when it does not write the code? This is the loop the author uses for design and development work.

## The premise, and its limit

Structure and process transfer well from a plan to a builder: file layout, components,
data flow, acceptance criteria. Taste and judgement under ambiguity do not. A builder fills small gaps with
safe defaults, and safe defaults are where a page starts to look generic. A second opinion on this design
called the premise "half right"; the upgrades below are the other half.

## The loop

1. **Plan.** Spec the milestone: intent, primary user action, components, constraints, and a
   split acceptance list (below). Name the files each task touches and the MAP rows that matter.
2. **Gold reference slice (planner).** The planner builds or polishes the *first* section itself. Builders
   imitate an example far better than they follow a spec. Everything after it is "like this".
3. **Build (one builder per page).** One builder per page keeps it coherent. The builder stops
   only on a blocking gap (no target, no done-criterion); everything else it decides, and writes down.
4. **DEVIATIONS.md (builder).** Every micro-decision the builder improvised outside the spec or the slice:
   one bullet each, reversible, plus any open question. This is what the judge reads instead of the code.
5. **Pre-audit.** A pass on a cheaper model checks only the machine-checkable column and the deterministic
   checks. It never judges taste.
6. **Judge (fresh session, evidence pack only).** A fresh session reads the evidence pack, not the
   build session's history. Cadence: per milestone, not per task.

## The evidence pack (target 12-18K tokens)

| Part | Size | Contents |
|---|---|---|
| Brief + split acceptance list | ~1-1.5K | page intent, primary action, `[Machine]` and `[Taste]` items |
| Deterministic checks + pre-audit | ~1-2K | build, lint, accessibility, responsive overflow, design-token compliance; passes one line each, failures expanded |
| Screenshots | ~6-10K, 4-6 images max | desktop and mobile above the fold, key section crops, 1-2 critical interactive states; no giant uncropped full pages |
| Computed-style extract | ~0.5K | rendered font families and sizes, line heights, spacing, contrast ratios |
| `DEVIATIONS.md` | ~0.5-1K | the builder's improvised decisions and open questions |
| Flagged code hunks only | ~1-2K | only diffs tied to a pre-audit flag or a deviation, never the full source |

The judge's verdict goes back as tasks: a fix list for the builder, or an updated slice.

## Example acceptance list (a hero section)

Three items a machine can check, three a judge has to look at:

1. `[Machine]` Typography, colour and spacing use design tokens only (no hard-coded hex or px); H1,
   subhead, primary CTA and hero media render above the fold at 1440x900 and 390x844.
2. `[Machine]` Hero media has an explicit aspect ratio (CLS = 0), valid `alt` text, and WCAG AA contrast
   (>= 4.5:1) on all overlaid text.
3. `[Machine]` The primary CTA has a valid target, a visible focus state, a tap area of at least 44x44 px on
   mobile, and there is no horizontal overflow between 390 and 1440 px.
4. `[Taste]` The hierarchy reads in under two seconds: the eye goes H1, focal image, CTA, with nothing
   competing.
5. `[Taste]` The layout carries the studio's own whitespace and rhythm, not a generic split-hero template.
6. `[Taste]` Image crop, tonal weight and headline rhythm feel like one piece; the mobile stack keeps the
   desktop hero's impact instead of collapsing into a cramped pile.

## DEVIATIONS.md example

```markdown
# DEVIATIONS — hero milestone
- Spec gave no mobile H1 size; used the type scale's step 5 (40px) to match the slice's ratio.
- Secondary CTA hidden under 390px: it wrapped to three lines. Reversible in hero.css:42.
- Open: the slice uses a 12-col grid, the pricing spec says 10. Kept 12 pending a decision.
```

## The agents

`agents/builder.md` and `agents/executor.md` both take one task with a target and a
done-criterion, read the MAP rows the brief names, and report: files changed, the command and output that
prove done, and what they did not do. `agents/reviewer.md` reviews a diff against its spec and
never fixes. `agents/mechanic.md` does file work that could be a shell script.

None of them fixes a model: the caller names one per task.
