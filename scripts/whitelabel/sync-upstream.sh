#!/usr/bin/env bash
# Prepare a DSimbot upstream sync branch with merge-based history.
#
# Usage:
#   ./scripts/whitelabel/sync-upstream.sh [upstream-ref]
#
# Defaults to upstream/master. Must run on the white-label development branch
# (rebrand by default) with a clean worktree. Does not push. On conflicts it
# leaves the sync branch checked out for manual resolution; on a clean merge it
# commits and runs the whitelabel residual check.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

BASE_BRANCH="${DSIMBOT_BASE_BRANCH:-rebrand}"
UPSTREAM_REF="${1:-upstream/master}"
STAMP="$(date +%Y%m%d-%H%M%S)"
SYNC_BRANCH="sync/upstream-${STAMP}"
BACKUP_TAG="pre-sync-${STAMP}"

log() { printf '→ %s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }

current_branch="$(git branch --show-current)"
if [[ "$current_branch" != "$BASE_BRANCH" ]]; then
  fail "must run on $BASE_BRANCH (currently ${current_branch:-detached HEAD}); switch first"
fi

if [[ -n "$(git status --porcelain)" ]]; then
  printf '✗ working tree is not clean; commit/stash before syncing:\n' >&2
  git status --short >&2
  exit 1
fi

log "fetching upstream"
git fetch upstream --prune

if ! git rev-parse --verify --quiet "${UPSTREAM_REF}^{commit}" >/dev/null; then
  fail "upstream ref not found: $UPSTREAM_REF"
fi

log "creating backup tag $BACKUP_TAG"
git tag -a "$BACKUP_TAG" -m "before syncing $UPSTREAM_REF"

log "creating $SYNC_BRANCH"
git switch -c "$SYNC_BRANCH"

log "merging $UPSTREAM_REF (merge commit, no rebase)"
if ! git merge --no-ff --no-commit "$UPSTREAM_REF"; then
  printf '\n✗ merge has conflicts; resolve them, then run:\n' >&2
  printf '  git add <resolved files> && git commit -m "sync: merge %s @ %s"\n' \
    "$UPSTREAM_REF" "$(git rev-parse --short "$UPSTREAM_REF")" >&2
  printf '  python3 scripts/whitelabel/check.py\n' >&2
  git status --short >&2
  exit 1
fi

if git status --porcelain | grep -Eq '^(UU|AA|DD|AU|UA|DU|UD) '; then
  printf '\n✗ unresolved paths remain; resolve them and commit manually:\n' >&2
  git status --short >&2
  exit 1
fi

if ! git diff --cached --quiet; then
  upstream_sha="$(git rev-parse --short "$UPSTREAM_REF")"
  git commit -m "sync: merge ${UPSTREAM_REF} @ ${upstream_sha}" >/dev/null
else
  log "no upstream changes to merge"
  git reset --hard HEAD >/dev/null
  git switch "$BASE_BRANCH"
  git branch -d "$SYNC_BRANCH"
  exit 0
fi

if [[ "${SKIP_WHITELABEL_CHECK:-}" != "1" ]]; then
  log "running whitelabel residual check"
  python3 scripts/whitelabel/check.py
fi

cat <<EOF

✓ Created $SYNC_BRANCH

Next steps:
  1. Review the merge and run the affected test suites.
  2. Push for review:  git push origin $SYNC_BRANCH
  3. Merge into $BASE_BRANCH with a merge commit (no squash/rebase).
  4. Deliver to dstech only after the public line is validated.
EOF
