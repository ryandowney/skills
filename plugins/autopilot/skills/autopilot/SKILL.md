---
name: autopilot
description: Autopilot conductor — one lap of the development loop with no person watching. Reads the repo's autopilot config, direction and board, has /autopilot-owner pick ONE slice and brief it (with /ux-steward for UI), then drives the factory's own stage skills (plan, execute, fix, verify, ship) with evidence and an independent judge at the gates instead of a person, and the guard script refusing any push that breaks a rule. Shadow mode (the default) builds and ships nothing — it records what it would have done in docs/autopilot/shadow/. Invoke as /autopilot [shadow | live | status | pause | resume] [--card <id>].
---

# autopilot — one lap, then back to the board

Every lap starts and ends at the board. The person sets direction (`direction.md`) and answers only
their own calls (the **Needs you** column); everything else is picked, built, checked and shipped by
agents whose work is judged by **evidence and code**, never by their own say-so.

This is the manual factory's loop with a different driver. It reuses the factory's stage skills
unchanged and replaces only what waits on a person: the `factory` conductor (its gates never relax),
`product-owner` (→ `autopilot-owner`), and `ui-triage` / `ux-design` (→ `ux-steward`). Design and
rationale: the plugin's README, and `docs/autopilot.md` in the skills repo.

**Requires** the `factory` plugin from the same marketplace. If `factory:factory-plan` is not an
available skill, stop: say "autopilot needs the factory plugin (`claude plugin install
factory@downey-skills`)" and do nothing else.

`GUARD=${CLAUDE_PLUGIN_ROOT}/skills/autopilot/guard.py` — run it, never re-implement its checks in
prose (path matching included: `$GUARD tripwires <paths>`), and never edit it or the config during a
lap (both are tripwire paths). When `CLAUDE_PLUGIN_ROOT` is unset (a headless run, a subagent), find
it with `ls ~/.claude*/plugins/cache/*/autopilot/*/skills/autopilot/guard.py
~/.config/claude-code-*/plugins/cache/*/autopilot/*/skills/autopilot/guard.py 2>/dev/null | tail -1`, or the
marketplace source checkout's `plugins/autopilot/skills/autopilot/guard.py`. Never run a copy inside
the target repo.

**Roles when a skill can't be invoked.** The owner and the steward should each run in a fresh
subagent with their skill. When that is impossible (the skill isn't loaded there), the conductor may do
their work in-line by reading their SKILL.md files. The **Gate 2 judge is never done in-line**: no
fresh judge available → the slice parks.

---

## Arguments

| Argument | Does |
|---|---|
| *(none)* | One lap in the config's `mode` |
| `shadow` | One shadow lap, whatever the config says. An argument may only make a lap **more** careful |
| `live` | Refused unless the config already says `mode: live`. Going live is the person's edit to the config, never an argument |
| `status` | Read-only: mode, level, kill switch, lock, the board's columns with counts, Needs you items and how long each has waited, the last 7 shadow reports' agreement |
| `pause` / `resume` | Create / remove the kill file in the main checkout and, when the adapter has one, move a card into / out of **Paused**. Only when the person asks |
| `--card <id>` | Brief this card instead of letting the owner pick (still triaged against direction; a card that fails triage is reported, not built) |

## Inputs (all in the target repo; paths come from the config)

- **`docs/autopilot/config.yml`** — see the README for every key. Absent → stop and point at the README.
- **`docs/direction.md`** — read every lap. Sections marked "not answered yet" are not answers: never
  fill them in, never build on a guess at them.
- **The board** — through the adapter the config names; `references/board-adapters.md` defines the six
  operations. If the primary adapter is unreachable and `board.fallback: file` is set, use the file
  board and say so on the report's header line. "Unreachable" includes reachable but lacking the
  scopes the adapter needs. Never silently skip a board.
- **`docs/autopilot/decisions.md`** — every answer, rejection and revert. Read before picking.
- **`docs/ux/patterns.md`** — the pattern register (`ux-steward` keeps it).
- The repo's `CLAUDE.md` — its rules, commands, test stack and how it ships; it wins over any default
  here. Read `AGENTS.md` only when there is no `CLAUDE.md` (an untracked or older AGENTS.md is not a
  source).

## Every lap

### 0. Preflight (stop on any refusal, and say which)

1. `python3 $GUARD preflight --repo <main checkout>` — kill switch and config.
2. Board: `list` the **Paused** column. Any card there → paused; stop.
3. `python3 $GUARD lock --project <config project>` — one lap per machine, because each project needs
   its own test stack. `unlock` in every exit path, including failure.
4. Record `STARTED=$(date +%s)` for the budget.
5. Resolve the mode: config `mode`, made more careful by the argument. Resolve the level (1–4).

### 1. Owner: pick and brief → `/autopilot-owner pick`

Run `autopilot-owner` in a fresh subagent with the config, direction, decisions, pattern register and
the board listing. It returns ONE of:
- **a brief** for one slice (written to the scratchpad in shadow, to `docs/autopilot/briefs/` on the
  lap branch in live) — or
- **nothing to do** with the reason (empty Ready and nothing in Suggested fits direction and level) — or
- **questions only** — Needs you items to file.

In live mode the owner's board moves happen through the adapter: the chosen card to **Building**,
triage results (Suggested → Ready / Parked with a one-line reason as a comment), and new Needs you
cards. In shadow mode **nothing is written to the board**; the would-be moves go in the report.

### 2. Design, when the slice has UI → `/ux-steward design <brief>`

The owner's brief says whether UI changes. If it does, `ux-steward` writes the design doc (components
to reuse, states, copy, the acceptance checklist `ux-review` checks) and, in live mode only, mocks on
the person's design canvas. A change to a pattern used across many screens becomes a Needs you card
and the slice waits; a change to one screen it decides itself.

### 3. Acceptance tests, from the brief, before any code

Live: cut the **lap branch** `autopilot/<slug>` in a fresh worktree off the base branch, the repo's
way. Every later stage works in it; nothing is ever built in the person's checkout.

A **fresh** subagent that sees only the brief (and the design doc's checklist), the repo's e2e
conventions and the running isolated stack — never the plan or the build — turns each "Done means…"
line into a browser acceptance test. Commit them alone as the lap branch's first commit,
`acceptance: <slug>`, and record the sha as `ACCEPTANCE`. Run them: each must **fail** on the base
(for a bug, that failing run is the reproduction; no failing run → no reproduction → park the bug). A
test that passes before the build proves nothing about the change; rewrite it, or mark it a **guard**
(a "nothing else broke" line, e.g. no error shown) — guards may pass on the base, but at least one test
per slice must fail on it. The writer follows the repo's e2e folder and copies the conventions of the
spec nearest the screen. Shadow mode runs nothing: it lists each test with its **predicted** result on
today's code (fail / guard) and why.

### 4. Plan → `factory:factory-plan <brief> --brief <brief>`

Run it in a fresh subagent with this instruction added: *"Running under autopilot. Skip step 4's
`/ui-triage`, `/ux-design` and `/product-owner review`: the design is `<design path or "none">` — link it
and add its acceptance checklist to the verification matrix."* In shadow mode tell it to write the plan
to the scratchpad, not the repo.

**GATE 1 (owner).** `autopilot-owner gate1 <plan> <brief>` approves only when ALL hold, and records each
as a yes/no with the evidence:
- every contract line traces to the brief, and every brief line to a contract or acceptance test;
- the plan touches no tripwire path, unless an approved Needs you card covers exactly this: pipe the
  plan's affected paths to `$GUARD tripwires --repo <repo>` (exit 12 = a hit). The guard repeats the
  check on the real diff at ship time, so a miss here costs the whole build;
- the slice fits the level (1 bug with a reproduction · 2 UI polish inside existing patterns · 3 small
  feature: about 30 files or fewer, no migration, no new screen, no new entity, no auth boundary ·
  4 larger). Over the level → split it, or Parked with the reason;
- route `direct`/`bugfix`/`single-unit`/`small` per the factory's table; `full` only at level 4.

Not approved → the card goes to Parked (live) with the owner's reason, and the lap ends. **Shadow mode
stops here**: write the report (below) and finish. A shadow lap may skip `factory-plan` when the budget
is short (a **dry** lap); then Gate 1 says "not run: no plan", predicts the affected paths from the
code, and runs them through `$GUARD tripwires`.

### 5. Build (live only) → `factory:factory-execute`, then `factory:factory-fix`

Exactly as the factory conductor would run them for the chosen route, in the lap worktree. Tests only ever on the **isolated stack** named in the config — never the
person's real stack or data; if the isolated stack cannot be brought up, park the slice. Pass the design
path to `factory-fix` so `ux-review` runs. Count review rounds; over `budget.max_review_rounds` → park.

### 6. Verify (live) → `factory:factory-verify <plan>`

On the lap branch against the isolated stack, before anything ships. Evidence goes to the per-branch
evidence folder; it is linked on the card, not posted to a PR that may not exist.

### 7. GATE 2: evidence, then an independent judge

Mechanical first — all must hold, or the slice is parked:
- the acceptance tests from step 3 pass, untouched (the guard checks `--acceptance-commit`);
- `factory-fix` verdict PASS; `factory-verify` matrix has no FAIL;
- the repo's own required checks (its CLAUDE.md list) are green.

Then a **fresh judge** subagent — ideally the repo's product reviewer agent when it has one (for
example `alchinera-product-expert`), else a general agent — gets ONLY the brief, the design checklist
and the running isolated app. Never the plan, the diff discussion or the build transcript. It answers
per "Done means…" line: met / not met / unclear, with what it saw. Any not met → park. Unclear on a
visual question → ship behind the "new" flag (below) and ask in the digest.

**The owner never accepts its own slice.** The judge is never the agent that wrote the brief.

### 8. Ship (live) — the guard first, every time

```bash
python3 $GUARD check --repo <lap worktree> --base origin/<base> --head HEAD \
  --acceptance-commit $ACCEPTANCE --main-checkout <the person's checkout> \
  --started $STARTED --review-rounds <n> [--approval <card id>]...
```

Non-zero → do not push. Park the slice with the guard's message as the comment. Never work around a
refusal (a smaller push, another tool, a different path): the refusal IS the answer.

Then the repo's way, per `ship` in the config:
- `push` — rebase onto the base branch, re-run the guard (the rebase changes what is pushed), push.
- `pr` — `factory:factory-ship` (PR, CI to green). Merge only when the config has `merge: auto`;
  otherwise the card goes to Needs you as "merge?" with the evidence.

**Visual changes ship behind a "new" flag.** A *visual change* is one that changes how an existing
screen or pattern looks or behaves (layout, density, a control moved or removed, a new pattern). Adding
content inside an existing pattern (rows in a list, a field rendered like its neighbours) is not. A
visual change lands switched off or marked new, the repo's way (a feature flag, a "New" badge, an
opt-in setting); when the repo has no such mechanism, it ships as its own commit, and the digest gives
the person keep / not this with the revert ready. Building a flag mechanism is a slice of its own.

Then: card → **Shipped** with the commit / PR, the evidence link and the judge's verdict as a comment.

### 9. Close the lap

Always, on every exit path: `$GUARD unlock`; remove lap worktrees the lap made (only when
`git status --porcelain` there is empty); stop only the processes this lap started; leave the
isolated stack as the repo's recipe says.

---

## Shadow mode (the default)

Runs steps 0–4 and records, builds nothing, ships nothing, writes nothing to the board or the canvas.
The report is the **only** repo write: `docs/autopilot/shadow/YYYY-MM-DD.md` (append a section if
the file exists — several laps a day are fine), from `references/shadow-report.md`. Briefs and plans go
to the scratchpad. With `shadow_commit: true` commit the report alone on a branch off the base in its
own worktree and push it through the guard (which in shadow mode refuses any path outside the shadow
folder); with `shadow_commit: false`, or when the person asked for a dry run with no commit, leave it
uncommitted.

**Agreement is the point of shadow.** Each report's first section grades the previous report: did the
person (or their own sessions) build what the owner picked, something else, or nothing? Read `git log`
since then, the board and decisions.md. Count agree / disagree / unknown. `status` shows the running
tally; widening to live is the person's call, made on that tally.

## Autonomy levels and stepping back

The level is in the config and only the person raises it. After any revert of an autopilot commit, or a
"not this" in decisions.md for one, count the last 10 shipped slices: 2 or more reverts / not-this →
file a Needs you card recommending dropping one level, and run at one level lower until answered
(a lap may always be more careful than the config).

## The digest (live)

Once a day, the lap that runs after `digest_hour` (config) writes the digest to the board as one card
in Needs you titled "Digest YYYY-MM-DD": shipped (with evidence links and screenshots), fixed, parked
and why, questions waiting and their age. Each shipped item offers **keep** / **not this**; the answers
the person gives go to decisions.md on the next lap, dated. Weekly (Mondays), the same card adds the
week: shipped, reverted, parked, questions asked, median wait.

## Production issues

Not active until the repo's config has `production.enabled: true`, which needs a deployed environment
with error capture, health-gated deploys and automatic rollback. Until then, a production report
(from the person or their assistant) is just a Suggested card with `kind: bug`. The rules for when it
is enabled — fingerprinting, reproduce-first, the daily cap, never repairing data — are in the README.

## Never

- push without a zero exit from the guard, or after changing what was checked;
- edit the guard, the config, `direction.md`, or an acceptance test after its commit;
- test against the person's real stack or data;
- decide one of the person's calls (direction.md's list) — file Needs you and move on;
- accept its own slice, or let the judge see the build conversation;
- retry a parked slice in the same lap, or loop on a failing stage past the budget;
- leave the lock held.

## Output (to the person, or the log when headless)

Mode and level · the card picked and why (or why nothing) · each gate's decision with evidence ·
what shipped (commit / PR, evidence) or where it parked and why · Needs you items filed · the report
path (shadow) · anything left running or on disk.
