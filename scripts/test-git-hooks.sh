#!/usr/bin/env bash
# Verify the public push guard and the whitelabel residual check.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

bash -c '
  set -euo pipefail
  source "$1"
  for ref in refs/heads/master refs/heads/rebrand refs/heads/whitelabel/dsimbot refs/heads/release/v4.9.8 refs/heads/sync/upstream-20261218 refs/tags/v4.9.8-dsimbot.1; do
    public_branch_allowed "$ref" || { echo "expected allowed: $ref"; exit 1; }
  done
  for ref in refs/heads/develop refs/heads/internal refs/heads/feature/x refs/tags/latest; do
    if public_branch_allowed "$ref"; then echo "expected blocked: $ref"; exit 1; fi
  done
  for path in RESEARCH.md reports/notes.md .agentbuddy/config .octop/config; do
    public_path_blocked "$path" || { echo "expected blocked path: $path"; exit 1; }
  done
  for path in dev-docs/whitelabel-branch-workflow.md web/src/main.ts scripts/whitelabel/check.py; do
    if public_path_blocked "$path"; then echo "expected allowed path: $path"; exit 1; fi
  done
' bash "$repo_root/scripts/git-hooks/common.sh"

python3 "$repo_root/scripts/whitelabel/check.py"
echo 'DSimbot git hook coverage checks passed'
