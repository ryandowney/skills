---
name: factory
description: Software-factory conductor. Drives a feature or a bug fix from a spec to a merge-ready, browser-verified PR — product-owner shaping (stories, states, simplifications, open questions) → plan (with UI triage, UX design when there is real UI, and a product review) → contracts as code → parallel lanes → integration → whole-diff review and fix → optional stress test → PR and CI → full browser click-through with GIF evidence posted to the PR and issue. Two human gates (approve the plan; review and merge). Invoke with a spec, a spec file, or `bug <description or issue>`. Invoke the stage skills to run one stage alone.
---

# factory — the conductor

Chains the pipeline and enforces the two human gates. **Gate 1** = approve the plan, its contracts,
its verification matrix, (for real UI) its design, and the product owner's decisions and open
questions. **Gate 2** = human review and merge, with the evidence in front of them. Everything
between runs without stopping.

Each stage is its own skill and runs standalone. This conductor holds the shared state — spec,
product brief, plan, branch, baseline, run manifest — and passes it along.

**Repo:** resolve, never hardcode: `REPO=$(git rev-parse --show-toplevel)`. Build, test, run and
worktree commands come from `AGENTS.md` / `CLAUDE.md`; when they disagree with a default here, they win.

**Models:** planning, Phase 0 contracts, every review, integration and orchestration → **Opus**.
Building, test writing and fixes → **Sonnet**. Mechanical steps — extracting the lane map, writing lane
briefs, creating and tearing down worktrees, running the full suites, watching CI — → **Haiku** at low
effort: they copy text or run a fixed command list, and judgment spent there buys nothing.
`/factory-execute` exposes each tier as an arg. **Every agent this skill or a stage skill spawns names
its model** (`model: "opus" | "sonnet" | "haiku"` on the `Agent` call, or the tier in the workflow):
an unnamed agent gets the session's default subagent model, which may be cheaper (or dearer) than the
tier it needs. That holds for work the conductor launches itself outside `/factory-execute` too — a
build, fix or test-hardening lane it spawns directly is a `sonnet` agent, never an unnamed one.

**Tokens:** spend them where they find defects. Every agent reads only what its job needs (lane
agents read a per-lane brief, not the whole plan, and every agent reads files by section after a
grep); a resume replays finished work from cache. None of this relaxes a gate below.

**Test runs are the conductor's call.** Agents write tests and run the *affected* tests as they go
(plus the plan's guard tests on a matching path). **The full suites run once per feature.** When the
repo has CI that runs them on the PR, that run is CI's, on the last push: integration runs each
stage's integration tests after its merge plus the guard tests, not the full suites
(`fullRunAtIntegration: false`). A repo with no CI, or a suite CI cannot run, keeps that suite's full
run local, at integration (`/factory-execute` does it). The trade: an indirect break shows up as a red
check on the PR instead of locally; nothing merges past it. Fix rounds run affected tests only.
**The browser (e2e) suite is the exception: it never runs whole per feature.** Wherever the full run
happens, the e2e command is the specs for the screens the feature touches (and for any screen calling an
API it changed), named in the plan; the whole e2e suite runs on a schedule against the main branch
(before a production deploy, at the least). A slow, serial browser suite re-run whole per PR costs an
hour or more and, in practice, its catches came from the feature's own specs. A repo whose rules say
otherwise wins. A spec red on main is fixed or deleted, never listed as a known failure and stepped
around run after run.
The conductor decides when a full run happens and acts on its result, but **never runs a suite in its
own context**: it hands the run to a runner (a `mechanicalModel` agent or a shell step) that writes the
output to a log and returns counts, failing test names and the log path.

**Heavy runs queue machine-wide.** Several sessions share one machine. A heavy run (a full suite, a
browser / e2e run, a database restore or reset, a full solution build) goes through
`${CLAUDE_PLUGIN_ROOT}/skills/factory/heavy-run.sh <label> -- '<command>'`, which holds a machine-wide
lock (one holder; `FACTORY_HEAVY_SLOTS` allows more), prints who holds it each minute while waiting, and
returns the command's exit code. A wait is not a hang. Lane-level unit tests of a touched class are not heavy.

**Build once per code state.** An agent that runs tests more than once against unchanged code builds
once, then runs them without rebuilding, the repo's way (its `AGENTS.md` / `CLAUDE.md` test commands,
e.g. a `--no-build` flag on its test script). A mutation changes code, so a mutation run rebuilds only the
project it touched where the tooling allows. A repo that documents no such way runs as today; say so at
Gate 2 as a speed-up the repo could take.

**Tests are budgeted, not maximised.** The plan sets each lane's budget: unit tests (mocking the layer
below) only where logic is dense, property or fuzz tests there; integration tests at the boundaries that
matter, run stage by stage as integration merges bottom-up; e2e only for the matrix's journeys. Quality
is judged by targeted mutation, not by count: the lane reviews mutate their high-risk lines only on plans
of more than three lanes; otherwise the one mutation pass is `/test-review`'s, in `/factory-fix`. The effort this saves goes to what
found the serious bugs: adversarial review with failure-mode reasoning, and real-stack smoke and stress.

**CI speed.** PR pushes run the **affected** tests (the same selection rules agents use); the full
suites run on merge to the integration branch and nightly. Don't rerun the whole e2e suite on every push
to a stacked branch. Where the repo's CI does not work this way yet, say so at Gate 2 rather than
waiting on full runs per push. The feature's one full run is CI's when CI runs the full suites on the
PR; when PR CI runs only affected tests, it stays at integration (`fullRunAtIntegration: true`).

**Watch for milestones, not steps.** While a workflow or CI runs, surface only lane done / blocked,
integration, the PR, CI green or red. Every relayed step lands in this context; on a six-lane run the
per-step events alone filled the window.

---

## Routes

Classify first. Judgment picks the route; the routes themselves are fixed.

| Route | When | What runs |
|---|---|---|
| `direct` | typo, copy, config, a single file with no test surface | just make the change |
| `bugfix` | a defect with a reproducible symptom | reproduce → fix → review → ship → verify (below) |
| `single-unit` | one handler-sized change | product brief when user-facing, plan + contracts (Gate 1), implement in-session, tests by a different subagent from the contract, `/factory-fix`, ship, verify |
| `small` | spans layers or apps but is small: about 30 files or fewer, no migration, no new screen, no new entity, no auth or permission boundary change | product brief when user-facing, plan with contracts and the verification matrix (Gate 1), `/factory-execute` with ONE lane owning every path and `laneReview: false` (Phase 0 contracts, one builder, tests by a different agent from the contract, no lane review), one integration stage, then `/factory-fix` (the only review and the only mutation pass), stress where step 7 requires it, ship, verify, Gate 2 |
| `full` | spans layers, new tests across tiers, an auth/permission boundary, a migration, or a new screen | the whole pipeline |

State the route and the one-line reason in the run manifest. Pick the first route that fits, in table
order; when torn between two, take the later one. Anything with a migration, a new screen, an auth
boundary or more than about 30 files is `full`.

---

## Pipeline (`full`)

1. **Baseline.** CI's result for the commit the branch starts from, when the repo has CI and that run
   is green (`gh run list --commit <base sha>`, or the repo's own way): record the run's link and counts
   when available. Run the full suites locally, by a runner (never in this context), only when there is
   no CI, CI did not run the suites for that commit, or it is red; then record what is red as known
   failures. It is also `/factory-execute`'s pre-flight — do not run it twice.
   Mass-Inconclusive or mass-skipped DB tests mean Docker is down — fix that first; it is not a baseline.

2. **Shape** → `/product-owner <spec> --delegated`. It reads the repo's PRDs, decisions, designs and
   existing screens and returns the **product brief**: stories with acceptance criteria, states,
   non-goals, the simplifications it chose, the decisions it took (marked *proposed — needs review*)
   and its open questions. When the human is still in the session and the spec is thin, run it
   interactively instead, before the run goes unattended. Skip it on `direct` and `bugfix`.

3. **Plan** → `/factory-plan <spec> --brief <brief path>`. It returns the plan with the decisions
   block, contracts, Phase 0 file list, lane map, smoke steps and verification matrix, and runs
   `/ui-triage` (and `/ux-design` when substantive, which has the product owner critique its design
   and mocks), then `/product-owner review` of the plan from the user's side.

   **GATE 1.** Present the summary, **the contracts in full**, the lane map, the verification matrix,
   the design's acceptance checklist, and from the product owner: the simplifications, every decision
   it took for review, and its open questions. Get approval (ExitPlanMode if plan mode is active,
   otherwise ask). Incorporate changes and re-confirm. **Do not proceed until approved.** Every later
   decision the user makes goes into the plan's decisions block, dated.

4. **Branch** — a fresh worktree off the base branch, the repo's way (a helper script if it has one).
   Never reuse a branch. Start the **run manifest** in the scratchpad (`<scratchpad>/factory/<slug>-run.md`
   — never in the repo, even when the plan is): route, branch, baseline, product brief, plan, UI-triage verdict and design path,
   then append the workflow run id and args file, each review round's verdict, the dispositions
   ledger, the verify verdicts and the evidence links. It is what makes a resume possible without
   archaeology. Then, in the worktree, `/product-owner record <brief>` writes the decisions approved
   at Gate 1 into the repo's decision log and PRD, dated and attributed, so they ship with the feature.

5. **Execute** → `/factory-execute`. Phase 0 contracts, parallel lanes, integration bottom-up one
   layer at a time (each stage's integration tests after its merge, fixed at the stage that failed).
   Pass the plan's Shared files that another plan owns as `foreignOwned`, and its rolling merge-ins as
   `laneMergeIn`; `fullRunAtIntegration: false` when CI runs the full suites on the PR; and
   `heavyRun` (the path of `heavy-run.sh`). Not green → read `stopped`, decide, resume.

6. **Whole-diff review + fix** → `/factory-fix`. The lane reviews each saw one lane; this catches what
   only shows across them (a field dropped between two layers that are each correct, a wire name
   spelled differently). Correctness + architecture + tests, plus `/ux-review --live` when UI triage
   said substantive and `/appsec-review` when the diff has security surface (the plan's Security
   surface section is not "none"). Fresh reviewers, to PASS or the cap.

   Security review sits here, not at the end of the pipeline: here its findings are fixed and
   re-reviewed by fresh eyes inside the same loop, and the stress pass and the browser verify then
   run against the fixed code. A security pass after verify would find the same things later and
   send the work back through review, stress and verify again.

7. **Stress — mandatory for anything with a queue, an external API or a user-facing flow** (and
   for risky dates or permissions); optional otherwise. Real-stack smoke and stress found the second
   tier of serious bugs in the overnight run, so this is where saved test effort goes. Hunt the bugs
   nobody listed: `/qa <branch>` if the qa plugin is installed, and/or 2–3 parallel agents each
   attacking one dimension against the running stack — the UI (rapid clicks, odd widths, long text,
   back/forward, closing or leaving mid-edit), the API (malformed and oversized input, races, someone
   else's ids, missing referenced data), messaging (the same message twice, a dependency throttling
   or timing out, upstream data moved or deleted), and dates (time zones, midnight, DST). Each derives its URLs from the repo's own env / port mechanism for its worktree
   (never a hardcoded port — another run may be up beside it) and writes any helper script under a
   per-run folder named for the branch, never at a shared name. They report; they do not fix. Confirmed in-scope bugs are fixed with a regression
   test, then **back through `/factory-fix`** so fresh reviewers see the fixes; the rest are reported.

8. **Ship** → `/factory-ship`. Commit, push, open the PR, CI to green. Do not merge. No local full run
   here when CI runs the suites.

9. **Verify** → `/factory-verify`. Every line of the verification matrix clicked through in the real
   browser, a GIF per flow, the database cross-checked. Fails are fixed with a regression test proven
   to fail on the old code and re-verified live; then the conductor runs `/factory-fix` over those
   fixes (fresh reviewers), pushes, and re-checks CI. **CI's run on that last push is the feature's
   one full run**; with no CI (or for a suite CI cannot run) the full run was integration's, and later
   fixes ran their affected and guard tests. The evidence
   goes to the per-branch evidence folder and is posted to the PR and the issue, as the repo's rules
   allow.

   **Before Gate 2, leave nothing behind**: `git worktree list` shows no lane worktrees (any the engine
   kept are named in the run manifest with the reason, and the user hears about them), no temporary
   evidence worktree, no browsers or dev servers the factory started, and every `QA-` row is gone.
   Run `/product-owner record <brief> --branch <branch>` so the decision log is current and every
   place a design or mock now lags the build is on the catch-up list; commit and push its doc edits
   to the PR branch (docs only — no re-review needed). In the same docs commit, append the run's
   line to the test ledger (see "Measuring the tests" below).

   **GATE 2 — handoff.** The PR URL, what shipped, test counts against the baseline, review verdicts,
   the verify matrix with its counts (PASS / FAIL / PARTIAL / SKIPPED), what is not verified and why,
   and where the evidence is, any worktree still on disk, and the product owner's design catch-up
   items and any decisions still marked for review, and the run's test line (catches by cause,
   bugs the tests missed, and the time the suites cost). The factory does **not** merge.

## Measuring the tests

Every run measures what its tests caught against what they cost, so the human can decide which
tests earn their keep. Collect it as the run goes, in the run manifest:

- **Caught by tests**: the `testCatches` from `/factory-execute` (lanes, integration stages,
  integration), from every `/factory-fix` round and from `/factory-verify`'s fix rounds. Each is a red
  test whose cause was found: `code` (it exposed a real defect), `test` (the code was right, the test
  had to change) or `flaky`, with its level (unit, integration, e2e, convention, property, guard).
- **Missed by tests**: bugs found another way, counted by where. Each confirmed blocker or
  should-fix in the `code` area from the lane reviews and the whole-diff review, each confirmed
  stress bug, each verify FAIL. For each, give the cheapest test level that should have caught it,
  when there is one.
- **Cost**: the seconds of the baseline full run (0 when the baseline was CI's), the integration
  full run (`null` when skipped for CI) and CI's run on the final push (`gh run view` timings, or
  "CI off"); the tests added (count of new test cases) and
  test lines added (`git diff --numstat` over the test paths).

At the docs commit before Gate 2, append one JSON line to `docs/factory/test-catches.jsonl` in the
repo (create it if missing):

```json
{"date":"YYYY-MM-DD","branch":"…","pr":123,"route":"full",
 "caught":{"code":0,"test":0,"flaky":0},"caughtByLevel":{"unit":0,"integration":0,"convention":0},
 "missed":{"review":0,"stress":0,"verify":0},"missedByLevel":{"unit":0,"integration":0,"e2e":0},
 "cost":{"baselineSec":0,"integrationSec":0,"ciSec":null,"testsAdded":0,"testLinesAdded":0},
 "items":[{"test":"…","level":"unit","cause":"code","what":"…"}]}
```

Put the counts in the PR body as a short "Test catches" section. Record honestly: zero catches is a
result, not a failure. When the human asks what the tests are worth, sum the ledger: catches with
cause `code` by level, against `test` and `flaky` (the upkeep), the missed bugs by level, and the
time.

## Route `bugfix`

1. **Baseline and branch** — a fresh branch off the base, and the baseline as in `full` step 1 (CI's
   green run for the base commit, else a local run), before anything changes.
2. **Reproduce on the branch, before any change.** `/factory-verify bug-before …` clicks through the
   reproduction and records a **before** GIF; write the failing regression test. No reproduction →
   stop and ask; a fix for a bug nobody can see is a guess.
3. **Gate 1 only when it matters**: if the fix changes intended behaviour, a contract, a migration or
   crosses layers, present the cause and the fix approach and wait for approval. Otherwise proceed.
4. **Fix.** Commit, then prove the test fails with the old code put back (`/factory-verify` §5).
5. **Review** → `/factory-fix` (correctness + tests; add architecture when the fix crosses layers).
6. **Ship**, then `/factory-verify bug …`: the reproduction now behaves (an **after** GIF), plus the
   neighbouring paths. Before and after are posted to the PR and the bug's issue. **Gate 2** as usual,
   with its test line. The bug itself counts as missed, with the level that should have seen it.

---

## Notes

- **Shell commands, for the conductor and every agent it briefs**: one git command per shell call,
  run inside the worktree; never chain git with `&&` / `;` / `|`, never `cd <dir> && git` or
  `git -C <dir>`, never git inside an inline script (`python -c`, a heredoc). Edit files with the
  file tools, and pass a long commit message with `git commit -F <file>` written by the file tools.
  Permission checks and worktree guards refuse compound commands they cannot verify, and every
  refusal stalls an unattended run on a prompt. Say this in every subagent brief that commits.
  GitHub API work (publishing evidence, comments) goes through a script file run as one command.
- **The conductor's working directory stays in the feature worktree.** Workflow agents start in the
  session's directory, so a conductor that `cd`s into a lane worktree to inspect a blocked lane leaves
  the next resume's integrator pinned there, unable to reach the feature worktree. Inspect lanes without
  moving: files and lane status files by absolute path with the file tools, a lane's commits by branch
  name from the feature worktree (`git log <lane branch>`, `git diff <feature branch>...<lane branch>`),
  and a lane's uncommitted state through a subagent. **Before any launch or resume, confirm `pwd` is the
  feature worktree**; move it back first if not.
- **Push and tracker conventions** live in `AGENTS.md` / `CLAUDE.md` and stored memory: base branch,
  whether PRs exist at all, whether Claude may write to the tracker, whether issue identifiers may
  appear in branches, commits or PRs. They win over every default here.
- If a stage stalls or an agent cannot finish, **stop and report**; do not loop blindly.
- Keep the living design docs current; that is part of the feature. `/product-owner` owns the
  decision log, the PRD and the design catch-up list; feedback that arrives mid-run goes through
  `/product-owner backlog`, which flags anything that widens the feature in flight.

## The stages, standalone

| Skill | Does | Edits? |
|---|---|---|
| `/product-owner` | Shape the PRD with the human, simplify, review plan and design from the user's side, own decisions and backlog | docs only |
| `/factory-plan` | Plan, contracts, lane map, verification matrix | no |
| `/ui-triage` | none / trivial / substantive UI | no |
| `/ux-design` | Design doc and acceptance checklist for real UI | no |
| `/factory-execute` | Contracts → lanes → integration | yes |
| `/factory-review` | Correctness + architecture + tests (+ UX), one verdict | no |
| `/ux-review` | UI against the design and the app's look | no |
| `/architecture-review` | House rules only | no |
| `/appsec-review` | A diff from an attacker's side: tenancy, roles, secrets, injection, hostile input | no |
| `/test-review` | Adversarial: do the tests prove intent? | no |
| `/test-write` | Tests written from a contract | yes |
| `/factory-fix` | Review → fix → re-review loop | yes |
| `/factory-ship` | Commit, PR, babysit CI | yes |
| `/factory-verify` | Browser click-through, GIFs, evidence posted | fixes only inside the factory |
| `/system-review` | Whole-repo audit, not a diff | no |
