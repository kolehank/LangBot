#!/usr/bin/env bash
# Install DSimbot git hooks (core.hooksPath -> scripts/git-hooks).
#
# Usage (from repo root):
#   ./scripts/install-git-hooks.sh
#
# Bypass for one command:
#   SKIP_HOOKS=1 git push ...
#   SKIP_WHITELABEL_CHECK=1 git push ...

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOOKS_DIR="$ROOT/scripts/git-hooks"

if [[ ! -d "$HOOKS_DIR" ]]; then
  echo "hooks directory not found: $HOOKS_DIR" >&2
  exit 1
fi

chmod +x "$HOOKS_DIR/common.sh" "$HOOKS_DIR/pre-push"
git -C "$ROOT" config core.hooksPath scripts/git-hooks

echo "Installed DSimbot git hooks -> scripts/git-hooks"
echo "  pre-push: public branch/path guard + whitelabel residual check"
