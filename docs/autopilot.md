# Autopilot: design

Status: **v0.1.0 built (2026-12-20), shadow mode only:** `plugins/autopilot`. Agreed in direction with Ryan on 2026-12-20. Diagram:
https://claude.ai/artifact/Q7RUabih8CenkGZXbPBq19

Autopilot lets a repo keep developing without its owner watching. A product owner agent picks the
next piece of work, a UX steward designs it, and the factory's existing engineering and QA stages
build, review, verify and ship it. The person sets the direction and answers only the decisions
that are theirs.

It is a **separate plugin** in this marketplace. The `factory` plugin is unchanged: anyone using the
factory keeps its two human gates, and only people who install `autopilot` get the loop.

## 1. One loop, two drivers

Every lap starts and ends at the board.

```
driver ─▶ brief ─▶ factory-plan ─▶ GATE 1 ─▶ factory-execute ─▶ factory-fix ─▶ factory-verify ─▶ GATE 2 ─▶ factory-ship
  ▲                                                                                                          │
  └──────────────── "what's next?" ◀── board ◀── "check the backlog" ◀─────────────────────────────────────────┘
```

| | Manual (today's factory) | Autopilot |
|---|---|---|
| Driver | The person: asks "what's next?" or brings the next thing | `autopilot-owner`, on a schedule |
| Brief | The person with `product-owner` and `ux-design` | `autopilot-owner` with `ux-steward` |
| Gate 1 | The person approves the plan; the run waits | Evidence and the owner, see §3; the person's calls go to Needs you |
| Gate 2 | The person reviews and merges | Evidence and an independent judge, see §3; otherwise the work is parked |
| When the person is needed | Twice per feature, blocking | Only for their calls, never blocking |

**The gates.** Gate 1 comes after planning and before any code: is this the right thing, built the
right way? Gate 2 comes after build, review and browser verification: was it built right, and do we
want it in?

## 2. Parts

### New skills (3)

- **`autopilot`**: the conductor. It runs the factory's stage skills in the factory's order and
  puts the owner and the evidence checks at the gates. It also holds the schedule and the budget,
  sends the digest, and takes in production issues. It exists because the `factory` conductor's
  gates never relax for a non-human.
- **`autopilot-owner`**: triages the board against `direction.md`, picks **one slice** per run and
  writes the brief before any code. It approves at Gate 1 within the rules in §3, and files the
  person's calls to Needs you. It **never accepts its own work** at Gate 2.
- **`ux-steward`**: the UX half of the product owner, and the heaviest part of it. Its job is the
  simplest UI that still delivers what `direction.md` requires.
  - **Pattern register** (`docs/ux/patterns.md` in the target repo). One entry per pattern: record
    list, record page, board, dialog, empty state, side panel, filters, bulk bar, and so on. Each
    entry holds its decision (keep / update / change), the Mobbin references behind it, the date
    it was last reviewed, and the screens that use it.
  - **One review per run.** Each run it reviews one pattern or screen. It searches Mobbin through the
    `mobbin:search` and `mobbin:redesign-screen` skills, pulls exact values from live sites, and
    reads the person's Taste profile.
  - **Decides:** *keep* if ours is as simple as the references; *update* when at least 3 references
    converge on something measurably simpler (fewer clicks, fewer visible controls, less to read);
    *change* if the pattern is wrong for the job.
  - **Simplicity test on every screen.** Count the visible actions, the fields, and the clicks to
    the main task. For each element ask what someone loses if it goes; anything that answers
    "nothing" is cut. The capability list in `direction.md` stops it cutting something needed.
  - **Churn guard.** A pattern isn't re-reviewed within about 4 weeks unless a new screen needs it.
  - **Mocks first.** It designs on the person's design canvas before briefing engineering. A change
    to one screen it decides itself; a change to a pattern used across many screens goes to Needs
    you, with before and after mocks and the references.

### Reused from `factory`, unchanged (11)

`factory-plan`, `factory-execute`, `test-write`, `factory-fix`, `factory-review`,
`architecture-review`, `test-review`, `appsec-review`, `ux-review`, `factory-verify`, `factory-ship`.

### Not used on autopilot

`factory` (its gates wait for a person), `product-owner` (replaced by `autopilot-owner`), and
`ui-triage` and `ux-design` (replaced by `ux-steward`). All four stay in manual mode.

### Files and the board, in the target repo

- **`docs/direction.md`**, written by the person and read every run. It says:
  - who the product is for, and what a good week looks like for them;
  - the next 3 to 5 outcomes, in order;
  - what is out of scope;
  - the capabilities that must survive any simplification;
  - the list of **the person's calls**: money, their data, auth and permissions, anything
    outward-facing, and design changes across many screens.
- **The dev board**: one board that is both the backlog and the question inbox. Columns are
  Suggested, Ready, Building, Shipped, Parked and **Needs you**.
  - Anyone can add to it: the person, their executive assistant agent over MCP, the UX steward and
    production intake (§4).
  - The owner triages suggestions against `direction.md` and never builds one just because it was
    suggested.
  - The plugin stays generic about where the board lives: any board the agents can reach.
- **Board adapters.** The board may live in Alchinera or somewhere else, so the owner never touches a
  board directly. It does six things through an adapter: list cards by column, add a card, move a card,
  comment on a card (the brief, the result, why it was parked), ask the person (a card in Needs you,
  answer read later), and link evidence (a commit, screenshots). One line of the repo's autopilot config
  names the adapter:

  | Board lives in | Adapter |
  |---|---|
  | Alchinera | its MCP board and task tools; Needs you becomes an `input` task with one-click answers |
  | Linear | Linear's MCP server |
  | GitHub | issues plus a project board, through `gh` |
  | nowhere yet | `docs/autopilot/board.md` in the repo: always available, no service, easy to move later |

  Everything else (the owner, the guards, the loop) is the same whichever adapter a repo uses.
- **One owner per software project.** Autopilot is installed once; each repo it runs in brings its own
  `direction.md`, pattern register, board and isolated-stack ports. On one machine, runs are staggered,
  one project at a time, because each needs its own test stack.
- **`docs/autopilot/decisions.md`**: every answer the person gave and every rejection or revert,
  dated. The owner reads it each run, so it never asks the same question twice.

## 3. Guards: check the agent, don't trust it

The risk in an autonomous loop is an agent grading its own work and drifting from what the person
wants. Every guard below is either evidence or code, never just an instruction in a prompt.

**3.1 Evidence-based gates.**
- **Acceptance tests come from the brief, before the build.** At brief time a separate agent turns
  the brief's "done means…" lines into browser acceptance tests, before any code exists. This is
  the same idea as the factory writing unit tests from contracts.
- **Gate 2 is mostly mechanical:** the acceptance tests and every review pass, or the work is parked.
- **What still needs judgment goes to a fresh agent.** It gets only the brief and the running app,
  never the build conversation, and judges against the brief. It is a product reviewer agent like
  Alchinera's `alchinera-product-expert`.
- **The owner never accepts its own slice.**
- **Gate 1** is approved only when all of these hold:
  - the plan's contracts match the brief;
  - the tripwires in 3.2 show none of the person's calls;
  - the slice fits the current autonomy level (3.3).

**3.2 Guardrails in code.** A pre-push check script that the conductor runs and that cannot be
argued with:
- **Path tripwires.** The push is refused if the diff touches a configured path set and there is no
  approved Needs you card for this slice. The path set covers migrations, auth and permissions,
  money, outward-facing surfaces, and the shared design tokens.
- **Size cap.** A diff over a configured number of files or lines is refused. This keeps each slice
  small and cheap to revert.
- **Kill switch.** Nothing runs while the board has a card in **Paused** (or a `.autopilot-paused`
  file exists).
- **Budget.** Each run has a token or time budget and a cap on review rounds. Hitting either parks
  the slice; it is never retried indefinitely.
- **Isolation.**
  - Tests run only on an isolated test stack, never against live data.
  - Each run works in its own git worktree and rebases before it pushes.
  - It skips any slice that touches files with uncommitted work, so it never collides with the
    person's own sessions.

**3.3 Earned autonomy.**
- **Shadow mode first.** For about a week autopilot runs fully but ships nothing. It picks a slice,
  writes the brief and records how it would decide at each gate, while the person still drives. We
  measure how often it agreed with the person before trusting it.
- **Levels, widened on a good record:**
  1. bug fixes;
  2. UI polish within existing patterns;
  3. small features;
  4. larger features.

  Plans that touch the person's calls always go to them, at every level.
- **Stepping back.** Reverts or not-this verdicts above a threshold drop it back one level.

**3.4 The person's feedback closes the loop.**
- **Daily digest:** what shipped, what was fixed, and screenshots. Each item has **keep** or **not
  this**, and a revert counts as not this. Both go into `decisions.md`.
- **Weekly summary:** shipped, reverted, parked, questions asked, and how long they waited.

**3.5 Visual changes ship behind a "new" flag.** A change to how something looks lands switched off
or marked new. The person sees it in the digest and switches it on when it suits them. This makes
design acceptance asynchronous, and it is the guard against the product slowly drifting from the
person's taste.

## 4. Production issues, fixed without the person

Production issues are a second way into the same board. The factory's bug route already requires a
regression test that fails on the old code; autopilot adds the rest.

1. **Detect.** Server errors and 5xx responses, failed health checks, a nightly read-only browser
   run against production, and anything the assistant agent reports.
2. **One card per problem.** Cards are grouped by fingerprint: error type, top frame and route.
   Repeats add to a count, not a new card. Bugs jump ahead of features.
3. **Reproduce first,** on the isolated stack with a failing test. If it can't reproduce the
   problem, it doesn't fix it automatically.
4. **Fix through the loop,** with the same stages, reviews and gates as any other slice.
5. **Ship and watch.** Deploy behind a health check, and roll back automatically if errors rise.

**Ships unattended only when all of these are true:**
- reproduced, with a test that fails before the fix and passes after;
- inside the size cap;
- no tripwire path touched;
- every review and the browser suite green;
- under the daily cap on automatic fixes.

**Goes to Needs you instead:**
- anything else, with the reproduction and a proposed fix attached;
- **any repair of data** (code is fixed automatically, data never is);
- a problem that comes back after an automatic fix;
- a rollback that fired.

**Prerequisite:** a deployed environment with error capture, a health-gated deploy and automatic
rollback. The feature loop does not need any of this; the production loop does.

## 5. Rollout

1. **Write `docs/direction.md`** with the person: an interview, one question at a time.
2. **Audit the screens.** `ux-steward` audits the current screens against Mobbin and drafts
   `docs/ux/patterns.md`; the person reviews it once.
3. **Build the plugin, v0.1:**
   - the three skills;
   - the pre-push check script (3.2);
   - the board columns;
   - the digest.
4. **Shadow week** (3.3).
5. **Supervised laps.** A few laps with the person watching, at autonomy level 1–2.
6. **Nightly.** Schedule it nightly, one slice per run, and widen the level on the record.
7. **Production loop,** once a deploy with health checks and rollback exists.

## 6. First adopter: Alchinera

- **The board** is an Alchinera board. Its MCP tools (`list_boards`, `add_card`, `move_card`, …)
  are what the person's executive assistant agent already uses.
- **Needs you** cards become `input` tasks with one-click answers.
- **The isolated test stack** is the e2e stack in `e2e/.env`; the recipe is in Alchinera's
  `docs/handoff.md`. The person's real stack is never used for tests.
- **Tripwire paths:**
  - `src/7.Database/Alchinera.DbUp/Scripts/`;
  - the auth, OAuth and credential code;
  - money: `MoneyController`, the ledger and the `money` rules;
  - the lead form;
  - `apps/web/src/lib/styles/tokens.css`.
- **The design canvas** is "Alchinera · Design system and mocks".
- **Schedule:** a launchd job, like the triage worker, because the loop needs Docker on the
  person's machine.
- **Production loop:** blocked until Alchinera is deployed.

## 7. Open questions

- Should the owner be able to break a large suggestion into slices on its own, or ask first?
- How long should a parked slice wait before it is retried or dropped?
- Does the digest arrive as an Alchinera view, an email draft, or a board column?
