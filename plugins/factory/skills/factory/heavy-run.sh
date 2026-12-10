#!/usr/bin/env bash
# heavy-run.sh <label> -- <command...>
#
# Runs a heavy command (a full suite, a browser/e2e run, a database restore or reset, a full solution
# build) under a machine-wide lock, so parallel sessions queue instead of all running at once.
# One argument after `--` runs through `sh -c` (so `cd app && npm test` works); several run as given.
#
# Lock: mkdir directories under FACTORY_HEAVY_LOCK (default ~/.cache/factory-heavy.lock), one per slot
# (.1 .. .N, N = FACTORY_HEAVY_SLOTS, default 1), each holding the holder's pid, label and start time.
# A slot whose pid is dead is stale and is taken. Released on exit, INT and TERM. Exit code = the command's.
# Plain bash 3.2+ (macOS and Linux), no dependencies.
set -u

if [ $# -lt 3 ] || [ "$2" != "--" ]; then
  echo "usage: heavy-run.sh <label> -- <command...>" >&2
  exit 2
fi
label=$1
shift 2

base=${FACTORY_HEAVY_LOCK:-$HOME/.cache/factory-heavy.lock}
slots=${FACTORY_HEAVY_SLOTS:-1}
poll=${FACTORY_HEAVY_POLL:-5}
case $slots in ''|*[!0-9]*|0) slots=1 ;; esac
mkdir -p "$(dirname "$base")" || exit 2

held=""
child=""

release() {
  if [ -n "$held" ] && [ "$(cat "$held/pid" 2>/dev/null)" = "$$" ]; then
    rm -rf "$held"
  fi
  held=""
}

# A slot is stale when its holder is dead, or when it has no pid file a minute after it was made
# (its holder died between mkdir and writing it). Only one process reclaims at a time: the reclaim
# lock makes "check dead, then remove" atomic, so two waiters never both remove a fresh holder's lock.
reclaim() {
  dir=$1
  mkdir "$base.reclaim" 2>/dev/null || {
    # a reclaimer killed mid-way leaves this behind; it is never held for more than a moment
    if [ -n "$(find "$base.reclaim" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then rm -rf "$base.reclaim"; fi
    return
  }
  pid=$(cat "$dir/pid" 2>/dev/null)
  if [ -n "$pid" ]; then
    kill -0 "$pid" 2>/dev/null || rm -rf "$dir"
  elif [ -d "$dir" ] && [ -n "$(find "$dir" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
    rm -rf "$dir"
  fi
  rmdir "$base.reclaim" 2>/dev/null
}

try_take() {
  i=1
  while [ "$i" -le "$slots" ]; do
    dir="$base.$i"
    if mkdir "$dir" 2>/dev/null || { reclaim "$dir"; mkdir "$dir" 2>/dev/null; }; then
      held=$dir
      echo "$$" > "$dir/pid"
      echo "$label" > "$dir/label"
      date '+%Y-%m-%d %H:%M:%S' > "$dir/started"
      return 0
    fi
    i=$((i + 1))
  done
  return 1
}

holders() {
  i=1; out=""
  while [ "$i" -le "$slots" ]; do
    dir="$base.$i"
    if [ -d "$dir" ]; then
      out="$out${out:+; }$(cat "$dir/label" 2>/dev/null || echo '?') (pid $(cat "$dir/pid" 2>/dev/null || echo '?'), since $(cat "$dir/started" 2>/dev/null || echo '?'))"
    fi
    i=$((i + 1))
  done
  echo "$out"
}

on_signal() {
  [ -n "$child" ] && kill -"$1" "$child" 2>/dev/null
  release
  trap - "$1"
  exit "$2"
}
trap release EXIT
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM

waited=0
next_note=0
while ! try_take; do
  if [ "$waited" -ge "$next_note" ]; then
    echo "heavy-run: [$label] waiting $((waited / 60))m for: $(holders)" >&2
    next_note=$((next_note + 60))
  fi
  sleep "$poll"
  waited=$((waited + poll))
done
[ "$waited" -gt 0 ] && echo "heavy-run: [$label] got the lock after ${waited}s" >&2

# Run in the background and wait, so INT/TERM reach the trap at once; keep stdin attached.
if [ $# -eq 1 ]; then
  sh -c "$1" <&0 &
else
  "$@" <&0 &
fi
child=$!
wait "$child"
rc=$?
child=""
exit "$rc"
