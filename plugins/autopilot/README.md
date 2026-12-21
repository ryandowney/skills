# autopilot

The factory with a product owner at the wheel. One loop, two drivers: in **manual** mode the person
asks "what's next?" and runs `/factory` with its two human gates; in **autopilot** a product owner agent
picks the next slice from the board, a UX steward designs it, the factory's own stage skills build,
review, verify and ship it, and the person answers only the decisions that are theirs.

Design and rationale: [`docs/autopilot.md`](../../docs/autopilot.md) in this repo.
Diagram: https://claude.ai/artifact/Q7RUabih8CenkGZXbPBq19

**Status: v0.1.1, shadow mode only so far.** The guard script is tested (`--self-test`). One dry shadow
lap has run on Alchinera (2026-12-20) and its feedback is folded in; no live lap has run yet.

## Skills

| Skill | Does |
|---|---|
| `/autopilot` | The conductor: one lap. Preflight → owner picks and briefs → UX design → acceptance tests from the brief → `factory-plan` → Gate 1 (owner, on evidence) → `factory-execute` → `factory-fix` → `factory-verify` → Gate 2 (evidence + an independent judge) → guard → ship. `status`, `pause`, `resume` |
| `/autopilot-owner` | Triage against `direction.md`, pick ONE slice, write its brief, decide Gate 1, ask the person's calls in Needs you, record answers in `decisions.md`. Never builds; never accepts its own work |
| `/ux-steward` | The pattern register (`docs/ux/patterns.md`), one Mobbin-backed review per run (keep / update / change), the simplicity test, and the design doc for a slice with UI |

Reused from `factory`, unchanged: `factory-plan`, `factory-execute`, `test-write`, `factory-fix`,
`factory-review`, `architecture-review`, `test-review`, `appsec-review`, `ux-review`, `factory-verify`,
`factory-ship`. Not used on autopilot: `factory`, `product-owner`, `ui-triage`, `ux-design` — all four
stay as they are for manual mode, so **installing autopilot changes nothing for anyone using the
factory.**

## Install (per person, per profile)

```bash
claude plugin install factory@downey-skills     # if not already installed
claude plugin install autopilot@downey-skills
```

Install it only in the profile of the person who wants the loop; nobody else gets it. `sync.sh`
keeps installed copies current. Skills load in new sessions.

## Set up a repo

1. **`docs/direction.md`** — written by the person (an interview works best). Who it is for, the rule
   for choosing, Now / Next / Later, out of scope, capabilities that must survive, and the person's
   calls. The owner reads it every lap and never edits it.
2. **`docs/autopilot/config.yml`** — below.
3. **`docs/autopilot/decisions.md`** — starts empty; the owner appends.
4. **The board** — through an adapter (`skills/autopilot/references/board-adapters.md`):
   `alchinera`, `linear`, `github`, or `file` (`docs/autopilot/board.md`, always available).
5. **`docs/autopilot/shadow/`** — where shadow laps write their daily reports.

Then run shadow laps for about a week (`/autopilot`), read the reports, and only then set
`mode: live` and a level yourself.

## Config: `docs/autopilot/config.yml`

**Why there, and why YAML.** Everything autopilot keeps in a repo lives in one folder
(`docs/autopilot/`: config, board, decisions, shadow reports), so it travels with the repo, is reviewed
like any other doc, and is readable by the person who owns it. It is not under `.claude/` because that
folder holds Claude Code's own settings (often local and gitignored), and because the loop's rules are
the project's, not one tool's. YAML because a person edits it by hand and comments matter.

The guard parses a **strict subset** of YAML, with no dependencies: `key: value`, nested mappings by
indentation (spaces), block lists (`- item`), inline lists (`[a, b]`), quoted or plain strings,
integers, `true`/`false`, `#` comments. Anything else (anchors, multi-line strings, `{…}`) is refused
rather than guessed.

```yaml
project: Example            # names the lock and the reports
mode: shadow                # shadow | live. Only the person changes this.
level: 1                    # 1 bug fixes · 2 UI polish in existing patterns · 3 small features · 4 larger

board:
  adapter: file             # alchinera | linear | github | file
  name: Example             # board name (alchinera), project (linear), project number (github)
  fallback: file            # use the file board when the adapter is unreachable; omit to stop instead
  file: docs/autopilot/board.md

direction: docs/direction.md
decisions: docs/autopilot/decisions.md
patterns: docs/ux/patterns.md
shadow_dir: docs/autopilot/shadow
shadow_commit: true         # commit + push the shadow report (guard allows only shadow_dir)
canvas: <design canvas URL> # ux-steward's mocks, live mode only

base_branch: main
ship: push                  # push (straight to base, the repo's rule) | pr (factory-ship opens a PR)
merge: manual               # pr only: manual (Needs you "merge?") | auto
kill_file: .autopilot-paused
digest_hour: 7

budget:
  max_minutes: 120          # wall time per lap; over it, the slice is parked
  max_review_rounds: 3

size_cap:                   # a push over either is refused: split the slice
  max_files: 30
  max_lines: 800

tripwires:                  # a push touching any of these needs an approved Needs you card
  - db/migrations/          # trailing / = everything under it
  - "**/*Auth*"             # ** crosses folders, * does not
  - tokens.css              # no / = that file name at any depth

isolated_stack:             # where tests run. Never the person's real stack.
  env_file: e2e/.env
  recipe: docs/handoff.md#running-it
  ports: [5499, 5090]
  never: [5432, 3000]       # the person's real stack: never used for tests

judge: product-expert       # the repo's product reviewer agent, if it has one; else a general agent

production:
  enabled: false            # needs a deployed env with error capture, health-gated deploy, rollback
  daily_cap: 3
```

The config file and the guard script are **always** tripwires, whatever the list says.

## The guard — `skills/autopilot/guard.py`

Run before every push; the conductor never pushes on a non-zero exit and never works around one.

```bash
GUARD=${CLAUDE_PLUGIN_ROOT}/skills/autopilot/guard.py
python3 $GUARD --self-test                       # proves every rule on throwaway repos
python3 $GUARD preflight --repo .                # kill switch + config
python3 $GUARD tripwires --repo . <paths>...      # which paths are the person's calls (exit 12 = some)
python3 $GUARD lock --project Example            # one lap per machine; `unlock` on every exit
python3 $GUARD check --repo <worktree> --base origin/main --head HEAD \
  --acceptance-commit <sha> --main-checkout <person's checkout> \
  --started <epoch> --review-rounds <n> [--approval AP-12]...
```

| Exit | Refused because |
|---|---|
| 10 | paused: the kill file exists (in the worktree or the person's checkout) |
| 11 | shadow mode: the push changes something outside the shadow folder |
| 12 | a tripwire path, with no `--approval` card marked approved in decisions.md **on the base branch** (an approval added in the same push never counts) |
| 13 | over the size cap |
| 14 | collides with uncommitted work in the person's checkout |
| 15 | over the time budget or the review-round cap |
| 16 | the worktree has uncommitted tracked changes, or `--head` is not the checked-out commit |
| 17 | an acceptance test changed after its commit |
| 18 | another lap holds the lock |
| 2 | usage or config error |

It is a tripwire against drift and honest mistakes, not a sandbox: an agent that rewrote it could get
past it, which is why it and the config are always tripwires, and why the person reads every answer
autopilot acted on in the digest. The strongest approvals are the ones a server enforces: on the
`alchinera` adapter, only a person can resolve a Needs you task.

## Production issues (not active in v0.1)

With `production.enabled: true` (only once the repo has a deployed environment with error capture, a
health-gated deploy and automatic rollback): detect (5xx, failed health checks, a nightly read-only
browser run, reports from the person's assistant) → one card per fingerprint (error type, top frame,
route; repeats add a count) → reproduce on the isolated stack with a failing test, or don't fix it
automatically → fix through the same loop → ship behind the health check. Ships unattended only when
reproduced, inside the cap, no tripwire, every review and the browser suite green, and under
`daily_cap`. Never repairs data; a recurrence after an automatic fix, or a rollback, goes to Needs you.

## Open questions

- Should the owner split a large suggestion into slices on its own, or ask first? (v0.1: splits into
  new Suggested cards citing the parent; nothing is built from them until triaged.)
- How long does a parked slice wait before it is retried or dropped?
- Where does the digest arrive: a board card (v0.1), an Alchinera view, or an email draft?
- Scheduling: v0.1 has no schedule. A launchd job (macOS) or cron running
  `claude -p "/autopilot:autopilot"` in the repo comes after the shadow week.
