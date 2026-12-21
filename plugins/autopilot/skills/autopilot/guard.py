#!/usr/bin/env python3
"""autopilot guard: the checks an autonomous lap cannot argue with.

Usage
  guard.py preflight [--repo DIR] [--config PATH]
      Before a lap: refuses when paused (kill file), when the config is unreadable,
      or when another autopilot lap holds the machine lock.
  guard.py check [--repo DIR] [--config PATH] [--base REF] [--head REF]
                 [--approval CARD]... [--acceptance-commit SHA]
                 [--main-checkout DIR] [--started EPOCH] [--review-rounds N]
      Before every push: what is about to be pushed (base...head) must pass every rule.
  guard.py tripwires [--repo DIR] [--config PATH] PATH...   (or paths on stdin)
      Which of these paths are the person's calls? Prints each match and its pattern; exit 12
      when any matches. Use it at Gate 1 on the plan's affected paths, instead of matching by hand.
  guard.py lock --project NAME | unlock
      The machine-wide lap lock (one project at a time; each needs its own test stack).
  guard.py --self-test
      Builds throwaway git repos and proves every rule refuses what it should.

Exit codes (non-zero always means "do not push / do not run"):
  0  ok                      13  size cap exceeded
  2  usage or config error   14  collides with uncommitted work in the person's checkout
  10 paused (kill switch)    15  budget exhausted (time or review rounds)
  11 shadow mode violation   16  worktree not clean, or head is not the checked-out commit
  12 tripwire, no approval   17  acceptance tests changed after they were written
  18 locked by another lap

The guard is a tripwire against drift and honest mistakes, not a sandbox: an agent that rewrites
this script or the config could get past it. That is why the config file itself is always a
tripwire path, and why every approval must already be on the base branch (in decisions.md)
before the slice that relies on it -- a slice can never approve itself in the same push.

Plain Python 3.8+, standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OK, USAGE, PAUSED, SHADOW, TRIPWIRE, SIZE, COLLISION, BUDGET, DIRTY, ACCEPTANCE, LOCKED = (
    0, 2, 10, 11, 12, 13, 14, 15, 16, 17, 18)

DEFAULT_CONFIG = "docs/autopilot/config.yml"
LOCK_DIR = Path(os.environ.get("AUTOPILOT_LOCK", str(Path.home() / ".cache" / "autopilot.lock")))


class GuardError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- config (a strict YAML subset)

def _scalar(text: str):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_scalar(p) for p in inner.split(",")] if inner else []
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if text in ("true", "false"):
        return text == "true"
    if text in ("", "null", "~"):
        return None
    return text


def _strip_comment(line: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def parse_config(text: str) -> dict:
    """Mappings nested by indentation, block lists ("- item"), inline lists, scalars.
    Anything else (anchors, multi-line strings, flow mappings) is refused, not guessed."""
    root: dict = {}
    stack = [(-1, root)]  # (indent, container)
    pending = None  # (indent, parent dict, key) of a "key:" with no value yet
    for n, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw)
        if not line.strip():
            continue
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise GuardError(USAGE, f"config line {n}: indent with spaces, not tabs")
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if any(body.startswith(c) for c in ("&", "*", "|", ">", "{")):
            raise GuardError(USAGE, f"config line {n}: unsupported YAML ({body[:20]!r})")
        if pending and indent > pending[0]:
            p_indent, p_parent, p_key = pending
            p_parent[p_key] = [] if body.startswith("- ") or body == "-" else {}
            stack.append((p_indent, p_parent[p_key]))
        pending = None
        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise GuardError(USAGE, f"config line {n}: bad indentation")
        container = stack[-1][1]
        if body.startswith("- ") or body == "-":
            if not isinstance(container, list):
                raise GuardError(USAGE, f"config line {n}: list item where a key was expected")
            container.append(_scalar(body[1:]))
            continue
        m = re.fullmatch(r"([A-Za-z_][\w-]*)\s*:(.*)", body)
        if not m or not isinstance(container, dict):
            raise GuardError(USAGE, f"config line {n}: expected 'key: value', got {body!r}")
        key, rest = m.group(1), m.group(2).strip()
        if rest:
            container[key] = _scalar(rest)
        else:
            container[key] = None
            pending = (indent, container, key)
    return root


def load_config(repo: Path, path: str | None) -> tuple[dict, str]:
    rel = path or DEFAULT_CONFIG
    p = Path(rel) if os.path.isabs(rel) else repo / rel
    if not p.is_file():
        raise GuardError(USAGE, f"no autopilot config at {p}")
    cfg = parse_config(p.read_text(encoding="utf-8"))
    mode = cfg.get("mode")
    if mode not in ("shadow", "live"):
        raise GuardError(USAGE, f"config: mode must be shadow or live, not {mode!r}")
    level = cfg.get("level")
    if level not in (1, 2, 3, 4):
        raise GuardError(USAGE, f"config: level must be 1-4, not {level!r}")
    for key in ("tripwires",):
        if not isinstance(cfg.get(key), list) or not cfg[key]:
            raise GuardError(USAGE, f"config: {key} must be a non-empty list")
    size = cfg.get("size_cap") or {}
    for key in ("max_files", "max_lines"):
        if not isinstance(size.get(key), int) or size[key] <= 0:
            raise GuardError(USAGE, f"config: size_cap.{key} must be a positive integer")
    try:
        config_rel = str(p.resolve().relative_to(repo.resolve()))
    except ValueError:
        config_rel = rel
    return cfg, config_rel


# ---------------------------------------------------------------- globs

def glob_to_regex(pattern: str) -> re.Pattern:
    """gitignore-flavoured: '**' crosses directories, '*' and '?' do not; a pattern with no '/'
    matches the file name at any depth; a trailing '/' means everything under that directory."""
    pat = pattern.strip()
    if pat.endswith("/"):
        pat += "**"
    anchored = "/" in pat.rstrip("/")
    if pat.startswith("/"):
        pat = pat[1:]
    out, i = [], 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    body = "".join(out)
    return re.compile(("^" if anchored else "^(?:.*/)?") + body + "$")


def matching(paths: list[str], patterns: list[str]) -> dict[str, list[str]]:
    compiled = [(p, glob_to_regex(p)) for p in patterns]
    hits: dict[str, list[str]] = {}
    for path in paths:
        for raw, rx in compiled:
            if rx.match(path):
                hits.setdefault(path, []).append(raw)
    return hits


# ---------------------------------------------------------------- git

def git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise GuardError(USAGE, f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def changed(repo: Path, base: str, head: str) -> tuple[list[str], int]:
    """Every path the push changes (both sides of a rename) and added+deleted line count."""
    out = git(repo, "diff", "--numstat", "--no-renames", f"{base}...{head}")
    paths, lines = [], 0
    for row in out.splitlines():
        parts = row.split("\t")
        if len(parts) < 3:
            continue
        a, d, path = parts[0], parts[1], parts[2]
        paths.append(path)
        if a != "-":
            lines += int(a) + int(d)
    return paths, lines


def porcelain_paths(repo: Path, untracked: bool = True) -> list[str]:
    out = git(repo, "status", "--porcelain", "--untracked-files=" + ("all" if untracked else "no"))
    paths = []
    for row in out.splitlines():
        p = row[3:]
        if " -> " in p:
            old, new = p.split(" -> ", 1)
            paths += [old.strip('"'), new.strip('"')]
        else:
            paths.append(p.strip('"'))
    return paths


# ---------------------------------------------------------------- rules

def kill_file(repo: Path, cfg: dict) -> Path:
    return repo / (cfg.get("kill_file") or ".autopilot-paused")


def rule_paused(repo: Path, cfg: dict, main_checkout: Path | None):
    for root in [repo] + ([main_checkout] if main_checkout else []):
        k = kill_file(root, cfg)
        if k.exists():
            raise GuardError(PAUSED, f"paused: {k} exists. Remove it to let autopilot run again.")


def approvals_at(repo: Path, base: str, cfg: dict) -> str:
    rel = cfg.get("decisions") or "docs/autopilot/decisions.md"
    return git(repo, "show", f"{base}:{rel}", check=False)


def approved(card: str, decisions_text: str) -> bool:
    rx = re.compile(r"(?<![\w-])" + re.escape(card) + r"(?![\w-])")
    for line in decisions_text.splitlines():
        if rx.search(line) and re.search(r"\bapproved?\b", line, re.I) \
                and not re.search(r"\b(not this|rejected|declined)\b", line, re.I):
            return True
    return False


def tripwire_patterns(cfg: dict, config_rel: str) -> list[str]:
    """The config's list plus the two that are always tripwires: the config and this script."""
    return list(cfg["tripwires"]) + [config_rel, cfg.get("guard_self") or "**/autopilot/guard.py"]


def check(repo: Path, cfg: dict, config_rel: str, base: str, head: str, approvals: list[str],
          acceptance: str | None, main_checkout: Path | None, started: int | None,
          review_rounds: int | None) -> list[str]:
    notes: list[str] = []
    rule_paused(repo, cfg, main_checkout)

    budget = cfg.get("budget") or {}
    if started is not None and isinstance(budget.get("max_minutes"), int):
        used = (time.time() - started) / 60
        if used > budget["max_minutes"]:
            raise GuardError(BUDGET, f"budget: {used:.0f} min used, cap {budget['max_minutes']} min. "
                                     "Park the slice; do not retry in this lap.")
    if review_rounds is not None and isinstance(budget.get("max_review_rounds"), int):
        if review_rounds > budget["max_review_rounds"]:
            raise GuardError(BUDGET, f"budget: {review_rounds} review rounds, cap "
                                     f"{budget['max_review_rounds']}. Park the slice.")

    dirty = porcelain_paths(repo, untracked=False)  # untracked files are never pushed
    if dirty:
        raise GuardError(DIRTY, "worktree has uncommitted changes; the guard checks only what is "
                                "committed, so commit or drop them first:\n  " + "\n  ".join(dirty[:20]))
    if git(repo, "rev-parse", head).strip() != git(repo, "rev-parse", "HEAD").strip():
        raise GuardError(DIRTY, f"{head} is not the checked-out commit; check what you push")

    paths, lines = changed(repo, base, head)
    if not paths:
        notes.append("nothing to push")
        return notes

    if cfg["mode"] == "shadow":
        shadow_dir = (cfg.get("shadow_dir") or "docs/autopilot/shadow").rstrip("/") + "/"
        outside = [p for p in paths if not p.startswith(shadow_dir)]
        if outside:
            raise GuardError(SHADOW, f"shadow mode ships nothing: only {shadow_dir} may change, "
                                     "but this push changes:\n  " + "\n  ".join(outside[:20]))
        notes.append(f"shadow: {len(paths)} report file(s) only")
        return notes

    cap = cfg["size_cap"]
    if len(paths) > cap["max_files"] or lines > cap["max_lines"]:
        raise GuardError(SIZE, f"size cap: {len(paths)} files / {lines} lines changed, cap "
                               f"{cap['max_files']} files / {cap['max_lines']} lines. Split the slice.")

    hits = matching(paths, tripwire_patterns(cfg, config_rel))
    if hits:
        decisions = approvals_at(repo, base, cfg)
        good = [c for c in approvals if approved(c, decisions)]
        if not good:
            detail = "\n  ".join(f"{p}  (matches {', '.join(h)})" for p, h in sorted(hits.items())[:20])
            why = ("no --approval given" if not approvals else
                   f"none of {', '.join(approvals)} is marked approved in decisions.md on {base}")
            raise GuardError(TRIPWIRE, "tripwire: this push touches the person's calls and "
                                       f"{why}. File a Needs you card instead.\n  {detail}")
        notes.append(f"tripwire paths approved by {', '.join(good)}")

    if acceptance:
        acc_paths = [p for p in git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r",
                                    "--no-renames", acceptance).splitlines() if p]
        if not acc_paths:
            raise GuardError(USAGE, f"acceptance commit {acceptance} changes no files")
        later = git(repo, "diff", "--name-only", "--no-renames", acceptance, head, "--", *acc_paths)
        touched = [p for p in later.splitlines() if p]
        if touched:
            raise GuardError(ACCEPTANCE, "acceptance tests were changed after they were written "
                                         "from the brief; the build must satisfy them, not edit them:\n  "
                             + "\n  ".join(touched))
        notes.append(f"acceptance tests untouched since {acceptance[:10]}")

    if main_checkout:
        theirs = set(porcelain_paths(main_checkout))
        clash = sorted(theirs.intersection(paths))
        if clash:
            raise GuardError(COLLISION, "collides with uncommitted work in the person's checkout "
                                        f"({main_checkout}); skip this slice:\n  " + "\n  ".join(clash[:20]))

    notes.append(f"{len(paths)} files / {lines} lines, inside the cap")
    return notes


# ---------------------------------------------------------------- lock

def lock(project: str):
    LOCK_DIR.parent.mkdir(parents=True, exist_ok=True)
    try:
        LOCK_DIR.mkdir()
    except FileExistsError:
        info = (LOCK_DIR / "holder").read_text() if (LOCK_DIR / "holder").exists() else ""
        pid = re.search(r"pid=(\d+)", info)
        alive = False
        if pid:
            try:
                os.kill(int(pid.group(1)), 0)
                alive = True
            except (ProcessLookupError, PermissionError):
                alive = False
        if alive or (not pid and time.time() - LOCK_DIR.stat().st_mtime < 6 * 3600):
            raise GuardError(LOCKED, f"another autopilot lap holds {LOCK_DIR}: {info.strip() or 'unknown'}")
        shutil.rmtree(LOCK_DIR, ignore_errors=True)
        LOCK_DIR.mkdir()
    holder = os.environ.get("AUTOPILOT_HOLDER_PID") or str(os.getppid())
    (LOCK_DIR / "holder").write_text(f"project={project} pid={holder} since={int(time.time())}\n")


def unlock():
    shutil.rmtree(LOCK_DIR, ignore_errors=True)


# ---------------------------------------------------------------- self-test

def self_test() -> int:
    failures = []

    def expect(name, code, fn):
        try:
            fn()
            got = OK
        except GuardError as e:
            got = e.code
        if got != code:
            failures.append(f"{name}: expected exit {code}, got {got}")
        else:
            print(f"  ok  {name}")

    # parser
    cfg_text = """
# comment
mode: live   # trailing
level: 2
board:
  adapter: file
  file: docs/autopilot/board.md
size_cap:
  max_files: 3
  max_lines: 50
tripwires:
  - db/scripts/
  - "**/*Money*"
  - tokens.css
budget:
  max_minutes: 60
  max_review_rounds: 3
ports: [5499, 5090]
"""
    c = parse_config(cfg_text)
    assert c["mode"] == "live" and c["level"] == 2, c
    assert c["board"]["adapter"] == "file" and c["ports"] == [5499, 5090], c
    assert c["tripwires"] == ["db/scripts/", "**/*Money*", "tokens.css"], c
    print("  ok  config parser")
    expect("parser refuses flow mappings", USAGE, lambda: parse_config("a: 1\n{b: 2}\n"))

    # globs
    assert matching(["a/b/MoneyController.cs"], ["**/*Money*"])
    assert matching(["web/styles/tokens.css"], ["tokens.css"])
    assert matching(["db/scripts/039_x.sql"], ["db/scripts/"])
    assert not matching(["db/scriptsx/1.sql"], ["db/scripts/"])
    assert not matching(["src/a.cs"], ["src/*.ts"])
    assert matching(["src/x/y/a.cs"], ["src/**"])
    print("  ok  glob matching")

    tmp = Path(tempfile.mkdtemp(prefix="autopilot-guard-"))
    global LOCK_DIR
    saved_lock = LOCK_DIR
    LOCK_DIR = tmp / "lock"
    try:
        repo = tmp / "repo"
        repo.mkdir()
        run = lambda *a: git(repo, *a)
        run("init", "-q", "-b", "main")
        run("config", "user.email", "guard@example.invalid")
        run("config", "user.name", "guard")
        (repo / "docs/autopilot").mkdir(parents=True)
        (repo / "docs/autopilot/config.yml").write_text(cfg_text)
        (repo / "docs/autopilot/decisions.md").write_text("# Decisions\n- 2026-12-20 AP-7 approved (Ryan)\n"
                                                          "- 2026-12-20 AP-8 not this (Ryan)\n")
        (repo / "src").mkdir()
        (repo / "src/app.cs").write_text("one\n")
        run("add", "-A")
        run("commit", "-qm", "base")
        cfg, rel = load_config(repo, None)

        def commit(path, text, msg="c"):
            p = repo / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            run("add", "-A")
            run("commit", "-qm", msg)
            return run("rev-parse", "HEAD").strip()

        def branch(name):
            run("checkout", "-q", "-B", name, "main")

        go = lambda **kw: check(repo, cfg, rel, "main", "HEAD", kw.get("approvals", []),
                                kw.get("acceptance"), kw.get("main_checkout"), kw.get("started"),
                                kw.get("rounds"))

        branch("small")
        commit("src/app.cs", "one\ntwo\n")
        expect("small change passes", OK, go)

        expect("budget: time", BUDGET, lambda: go(started=int(time.time()) - 3 * 3600))
        expect("budget: review rounds", BUDGET, lambda: go(rounds=4))

        branch("big")
        for i in range(4):
            commit(f"src/f{i}.cs", "x\n")
        expect("size cap: files", SIZE, go)
        branch("long")
        commit("src/app.cs", "".join(f"{i}\n" for i in range(80)))
        expect("size cap: lines", SIZE, go)

        branch("money")
        commit("src/MoneyController.cs", "x\n")
        expect("tripwire without approval", TRIPWIRE, go)
        expect("tripwire with an unknown card", TRIPWIRE, lambda: go(approvals=["AP-9"]))
        expect("tripwire with a rejected card", TRIPWIRE, lambda: go(approvals=["AP-8"]))
        expect("tripwire with an approved card", OK, lambda: go(approvals=["AP-7"]))
        branch("self-approve")
        commit("docs/autopilot/decisions.md", "- AP-99 approved\n")
        commit("db/scripts/039.sql", "x\n")
        expect("an approval added in the same push does not count", TRIPWIRE,
               lambda: go(approvals=["AP-99"]))
        branch("config")
        commit("docs/autopilot/config.yml", cfg_text.replace("max_files: 3", "max_files: 300"))
        expect("the config itself is a tripwire", TRIPWIRE, go)
        branch("tokens")
        commit("web/styles/tokens.css", "x\n")
        expect("basename tripwire", TRIPWIRE, go)

        branch("acceptance")
        acc = commit("e2e/accept.spec.ts", "expect(1)\n", "acceptance")
        commit("src/app.cs", "fix\n")
        expect("acceptance untouched passes", OK, lambda: go(acceptance=acc))
        commit("e2e/accept.spec.ts", "expect(true)\n")
        expect("acceptance edited is refused", ACCEPTANCE, lambda: go(acceptance=acc))

        branch("dirty")
        commit("src/app.cs", "a\n")
        (repo / "src/app.cs").write_text("uncommitted\n")
        expect("dirty worktree", DIRTY, go)
        run("checkout", "-q", "--", "src/app.cs")

        mine = tmp / "mine"
        run("worktree", "add", "-q", str(mine), "main")
        (mine / "src/app.cs").write_text("person's edit\n")
        branch("collide")
        commit("src/app.cs", "b\n")
        expect("collision with the person's uncommitted work", COLLISION,
               lambda: go(main_checkout=mine))
        (mine / "src/app.cs").write_text("one\n")
        expect("no collision once they commit or revert", OK, lambda: go(main_checkout=mine))

        (repo / ".autopilot-paused").write_text("")
        expect("kill switch", PAUSED, go)
        (repo / ".autopilot-paused").unlink()
        (mine / ".autopilot-paused").write_text("")
        expect("kill switch in the person's checkout", PAUSED, lambda: go(main_checkout=mine))
        (mine / ".autopilot-paused").unlink()

        branch("shadow-ok")
        cfg["mode"] = "shadow"
        commit("docs/autopilot/shadow/2026-12-20.md", "report\n")
        expect("shadow: report only passes", OK, go)
        commit("src/app.cs", "c\n")
        expect("shadow: any other path is refused", SHADOW, go)
        cfg["mode"] = "live"

        expect("lock", OK, lambda: lock("a"))
        os.environ["AUTOPILOT_HOLDER_PID"] = str(os.getpid())
        unlock()
        lock("a")
        expect("second lap is refused while the first is alive", LOCKED, lambda: lock("b"))
        unlock()
        os.environ["AUTOPILOT_HOLDER_PID"] = "999999"
        lock("a")
        os.environ.pop("AUTOPILOT_HOLDER_PID")
        expect("a dead holder's lock is reclaimed", OK, lambda: lock("b"))
        unlock()

        expect("tripwires subcommand: a hit", TRIPWIRE,
               lambda: (_ for _ in ()).throw(GuardError(main(["tripwires", "--repo", str(repo),
                        "src/MoneyController.cs", "src/app.cs"]), "")) )
        expect("tripwires subcommand: no hit", OK,
               lambda: None if main(["tripwires", "--repo", str(repo), "src/app.cs"]) == 0
               else (_ for _ in ()).throw(GuardError(1, "")))

        bad = tmp / "bad.yml"
        bad.write_text(cfg_text.replace("mode: live", "mode: yolo"))
        expect("unknown mode is refused", USAGE, lambda: load_config(repo, str(bad)))
    finally:
        LOCK_DIR = saved_lock
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("SELF-TEST FAILED:\n  " + "\n  ".join(failures))
        return 1
    print("self-test passed")
    return 0


# ---------------------------------------------------------------- main

def main(argv: list[str]) -> int:
    if argv[:1] == ["--self-test"]:
        return self_test()
    ap = argparse.ArgumentParser(prog="guard.py", description="autopilot guard")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("preflight", "check"):
        s = sub.add_parser(name)
        s.add_argument("--repo", default=".")
        s.add_argument("--config")
        s.add_argument("--main-checkout")
    c = sub.choices["check"]
    c.add_argument("--base", default="origin/main")
    c.add_argument("--head", default="HEAD")
    c.add_argument("--approval", action="append", default=[])
    c.add_argument("--acceptance-commit")
    c.add_argument("--started", type=int)
    c.add_argument("--review-rounds", type=int)
    tw = sub.add_parser("tripwires")
    tw.add_argument("--repo", default=".")
    tw.add_argument("--config")
    tw.add_argument("paths", nargs="*")
    lk = sub.add_parser("lock")
    lk.add_argument("--project", required=True)
    sub.add_parser("unlock")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "lock":
            lock(a.project)
            print(f"locked {LOCK_DIR}")
            return OK
        if a.cmd == "unlock":
            unlock()
            print("unlocked")
            return OK
        repo = Path(git(Path(a.repo), "rev-parse", "--show-toplevel").strip())
        cfg, rel = load_config(repo, a.config)
        if a.cmd == "tripwires":
            paths = a.paths or [l.strip() for l in sys.stdin if l.strip()]
            hits = matching(paths, tripwire_patterns(cfg, rel))
            for p, h in sorted(hits.items()):
                print(f"{p}  (matches {', '.join(h)})")
            if hits:
                print(f"{len(hits)} of {len(paths)} paths are the person's calls", file=sys.stderr)
                return TRIPWIRE
            print(f"none of {len(paths)} paths is a tripwire")
            return OK
        main_checkout = Path(a.main_checkout) if a.main_checkout else None
        if a.cmd == "preflight":
            rule_paused(repo, cfg, main_checkout)
            if LOCK_DIR.exists():
                holder = (LOCK_DIR / "holder").read_text().strip() if (LOCK_DIR / "holder").exists() else ""
                print(f"note: lock present ({holder}); 'lock' will refuse if its holder is alive")
            print(f"ok: mode={cfg['mode']} level={cfg['level']} "
                  f"board={(cfg.get('board') or {}).get('adapter', 'file')}")
            return OK
        notes = check(repo, cfg, rel, a.base, a.head, a.approval, a.acceptance_commit,
                      main_checkout, a.started, a.review_rounds)
        print("ok: " + "; ".join(notes))
        return OK
    except GuardError as e:
        print(f"REFUSED ({e.code}): {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
