#!/usr/bin/env bash
# Push the latest committed skill versions into every Claude profile on this machine.
# Run after committing a change here (remember to bump the plugin's version first).
set -euo pipefail

cd "$(dirname "$0")"

# Pull the latest first, so every machine syncs from the same head.
if git rev-parse --abbrev-ref @{upstream} >/dev/null 2>&1; then
  git pull --ff-only
fi
PLUGINS=$(python3 -c "import json; print(' '.join(p['name'] for p in json.load(open('.claude-plugin/marketplace.json'))['plugins']))")

run_profile() {
  local label="$1"; shift
  echo "== $label"
  local out
  for plugin in $PLUGINS; do
    # A plugin is opt-in per profile (autopilot is installed only where wanted): skip one this
    # profile does not have, but still fail loudly on any other update error.
    if ! out=$("$@" claude plugin update "$plugin@downey-skills" 2>&1); then
      if printf '%s' "$out" | grep -q "is not installed"; then
        echo "- $plugin: not installed in this profile, skipped"
        continue
      fi
      printf '%s\n' "$out" >&2
      return 1
    fi
    printf '%s\n' "$out"
  done
}

run_profile "claude (default)"  env -u CLAUDE_CONFIG_DIR
run_profile "claude-personal"   env CLAUDE_CONFIG_DIR="$HOME/.config/claude-code-personal"
run_profile "claude-paramata"   env CLAUDE_CONFIG_DIR="$HOME/.config/claude-code-paramata"

echo "Done. Restart running Claude sessions to pick up the new versions."
