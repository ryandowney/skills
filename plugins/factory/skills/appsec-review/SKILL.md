---
name: appsec-review
description: Security review of a diff from an attacker's side — builds the change's attack surface (every new or changed entry point, the data and ids it accepts, the secrets it touches, the outbound calls it makes), then tries concrete attacks against each: broken authorization and tenancy (someone else's ids), injection, secrets reaching logs or errors, SSRF and token handling on outbound calls, hostile input size, XSS and unsafe rendering, CORS / CSRF / headers, upload and download paths, config that fails open. Report-only; every finding is a concrete exploit scenario verified against the code, ranked blocker / should-fix / nit in the shape /factory-review consolidates. Runs inside /factory-review when the diff has security surface, or standalone on any branch.
---

# appsec-review — can someone who should not, do this?

Correctness asks "does it work?" Architecture asks "does it follow the rules?" This asks **"what
can a hostile caller make it do?"** The other reviews read the code as its author meant it; this
one reads it as someone with a valid session, a curl prompt and a reason to misuse it.

**Report only.** It edits nothing and commits nothing. `/factory-fix` fixes what it confirms.

`AGENTS.md` / `CLAUDE.md` win where they disagree with anything here: read their auth, secrets,
configuration and fail-closed rules first. A house rule about security is a security finding when
it is broken.

---

## 1. Scope

Default: the current branch against its merge-base with `origin/main`, plus uncommitted work.
`$ARGUMENTS` may name a ref range, a PR, `working`, `--plan <path>` (the plan's **Security
surface** section and its `NEVER` lines are the statement of intent), and `--live <base URL>` for a
running local stack the caller started for this review.

Read each changed file's full diff plus the code around it that decides access (the auth
middleware, the validation that runs before the handler, the accessor's filter). A missing check is
invisible in a three-line hunk.

## 2. The attack surface — write it down first

Before hunting, list every item the diff adds or changes, from the code, not the plan:

| Kind | What to list |
|---|---|
| Entry points | HTTP routes (method, path, auth policy), message / queue / webhook handlers, scheduled jobs, CLI commands |
| What each accepts | every id (is it the caller's?), every free-text field, every list (its size), every file, every enum or role value |
| Identity | where the caller's identity, role and tenant come from, and who decides each permission |
| Secrets and config | every secret read or written, every new config key, what happens when it is missing, blank or malformed |
| Outbound calls | every host called, who chooses the URL, what credential is attached, what happens on 4xx / 5xx / timeout / an oversized or malformed answer |
| Rendering | every place user- or third-party-supplied text reaches HTML, a URL, a header, a file name, a log line, a SQL or LIKE pattern, a shell |
| Dependencies | packages added or upgraded |

A diff with none of these has no security surface: say so in one line and return **PASS**.

## 3. Attack each item

For every row, try the attacks that apply and keep only what survives a read of the real code.

- **Authorization and ownership.** As a lower role (the app's least-privileged role, a disabled or
  not-yet-activated account, no token, a machine token on a human route): is it refused, by the gate
  production runs, before any work or outbound call? As **another user**, or an admin of **another
  tenant** (organisation, workspace, account) when the app has them: can any id in the request (a
  row, a parent, a child list, a group, a file) name something the caller does not own, and does the
  response or the error text leak that it exists? Does a list endpoint filter by tenant in the query
  itself? Is every refusal fail-closed (an exception, an unknown value or a missing config denies)?
- **Injection.** SQL built by concatenation or interpolation; `LIKE` / `ILIKE` patterns from typed
  text without escaping; raw SQL; shell or process arguments; HTML or Markdown rendered without
  escaping (`{@html}`, `innerHTML`, `dangerouslySetInnerHTML`, `v-html`); user text in a redirect URL,
  a header, a file path or a file name (traversal); deserialisation of untrusted types.
- **Secrets.** A secret value in a log line, an exception message, an error response, a test
  fixture that looks real, a commit, client-side code or an analytics event; an exception object
  logged where its message can carry a connection string or a token; a secret stored as
  configuration instead of in the secret store; a credential cached past its lifetime.
- **Outbound calls.** Can the caller influence the host or path (SSRF)? Is TLS verified? Is the
  token scoped to least privilege and sent only to its own host? Are response bodies bounded in size
  and parsed strictly? Does a third-party error body reach the user or the log?
- **Hostile input size and shape.** Missing body limits; unbounded lists; deep nesting; regexes
  open to catastrophic backtracking; quadratic work on crafted input; NUL and control characters
  where the store refuses them. The answer must be a clean 4xx, never a 500 or a hang.
- **Browser side.** Tokens in `localStorage`; CORS origins wider than needed or reflecting the
  request's origin; state-changing GETs; missing CSRF protection on cookie-authenticated writes;
  open redirects; security headers the repo sets elsewhere but this route skips.
- **Files.** Content type trusted from the client; executable or HTML content served inline from
  the app's origin; a download that can name another tenant's file; no size cap.
- **Abuse.** An operation that sends mail, posts to a third party or costs money with no rate or
  size limit; a bulk endpoint that multiplies another weakness.
- **Dependencies.** A new package that is unmaintained, typosquatted, or pulls a native binary;
  a version with a published advisory (check with the ecosystem's audit command when it is cheap).

With `--live`, probe the running local stack with curl or a short script: another tenant's ids, a
lower role, oversized and malformed bodies. Only a stack started for this review on a local
database: never a shared, staging or production one. Write helper scripts under the scratchpad,
never in the repo, and clean up what you create.

## 4. Verify

Each finding is **a concrete exploit**: who (which role, which tenant), the request or input, and
what they gain or break. Re-read the code path end to end and try to refute it: a gate earlier in
the pipeline, a filter in the accessor, a framework default. Keep only what survives. A live probe
that reproduces it is the strongest evidence; say when a finding is code-verified only.

Pre-existing weaknesses the diff did not touch are listed separately, not as findings, unless the
diff makes them reachable in a new way (a new bulk route in front of an old unbounded check is this
diff's finding).

## 5. Report

The attack surface table first (one line per item), then findings, most severe first, each with
`file:line`, severity, the exploit in one or two lines, and the concrete fix:

- **blocker** — a lower role or another tenant can read or change what it should not; a secret can
  reach a log, an error, the client or the repo; injection is reachable; a gate fails open.
- **should-fix** — a hostile input gives a 500 or unbounded work; an outbound answer is unbounded or
  leaks into output; a security header, limit or escape the repo applies elsewhere is missing here;
  a security test enters below the gate production runs.
- **nit** — defence in depth with no reachable exploit today.

End with one verdict line: **PASS** (no blocker or should-fix survived) or **CHANGES REQUESTED**
with the list. `/factory-review` consolidates this with the other reviews.
