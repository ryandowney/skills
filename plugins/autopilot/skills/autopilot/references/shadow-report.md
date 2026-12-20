# Shadow report template

Write `docs/autopilot/shadow/YYYY-MM-DD.md` from this. Append a `## Lap HH:MM` section when the
file already exists. Plain language; the person reads it in two minutes. Never invent a number:
anything not measured says "not measured".

```markdown
# Autopilot shadow · <project> · YYYY-MM-DD

Mode shadow · level <n> · board <adapter> (<fallback used? why>)

## Last pick vs what happened

Previous report: <path>. It would have picked <card> — <title>.
What happened since: <commits / board moves / decisions, with shas>.
Verdict: agree (the person built the same thing) / disagree (they built <x> instead; why it matters
for the owner's triage) / unknown (nothing built yet).
Running tally (all shadow reports): <a> agree · <d> disagree · <u> unknown.

## Lap HH:MM

### What it read
direction.md as of <sha> · decisions.md: <n> entries · board: <counts per column> ·
pattern register: <present / missing>.

### Triage (would-be board moves)
| Card | From → To | Why (against direction.md) |
|---|---|---|

### The pick
<card id · title>. Why this one, and why not the next two candidates.
Level check: fits level <n> because … / would need level <m>.
Person's calls touched: none / <which> → would file Needs you: "<question>" with options <…>.

### Brief
<the brief, or a link to it in the scratchpad if long: problem, who it is for, done means… lines,
non-goals, UI yes/no>

### Design (when UI)
<ux-steward's verdict: keep / update / change, with Mobbin references; the acceptance checklist>

### Acceptance tests it would write
One line per "done means…" line: the test, and what it would show failing on today's code.

### Gate 1 (how it would decide)
Plan: <scratchpad path> · route <route>.
- contracts ↔ brief: yes/no — <evidence>
- tripwires: none / <paths> → <approval card or Needs you>
- fits the level: yes/no — <why>
Decision: approve / park — <reason>.

### Gate 2
Not reached in shadow. It would ship only if: <the acceptance tests>, factory-fix PASS, verify with no
FAIL, and the judge (<agent>) finds every done-means line met.

### Needs you (would file)
- <question> — options <…> — why it is the person's call.

### Cost
Wall time <m> min · review rounds 0 · tokens not measured.
```
