#!/usr/bin/env bash
# Shared helpers for DSimbot git hooks (public branch guard + whitelabel check).

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

hook_skip() {
  [[ "${SKIP_HOOKS:-}" == "1" ]]
}

log_step() {
  printf '→ %s\n' "$*"
}

log_ok() {
  printf '✓ %s\n' "$*"
}

log_fail() {
  printf '✗ %s\n' "$*" >&2
}

public_branch_allowed() {
  case "$1" in
    refs/heads/master) return 0 ;;
    refs/heads/rebrand) return 0 ;;
    refs/heads/whitelabel/*) return 0 ;;
    refs/heads/release/*) return 0 ;;
    refs/heads/sync/upstream-*) return 0 ;;
    refs/tags/v*) return 0 ;;
    *) return 1 ;;
  esac
}

public_path_blocked() {
  case "$1" in
    RESEARCH.md|reports/*|.agentbuddy/*|.octop/*) return 0 ;;
    *) return 1 ;;
  esac
}

is_public_remote() {
  local remote="$1" url
  url="$(git -C "$ROOT" remote get-url "$remote" 2>/dev/null || true)"
  [[ "$remote" == "origin" || "$url" == *github.com* ]]
}

public_push_guard() {
  local remote="$1" remote_ref="$2" local_sha="$3" remote_sha="${4:-}"
  if ! is_public_remote "$remote"; then
    return 0
  fi

  if ! public_branch_allowed "$remote_ref"; then
    log_fail "public remote '$remote' only allows master, rebrand, whitelabel/*, release/*, sync/upstream-*, or v* tags (got ${remote_ref})"
    log_fail "push internal branches to dstech instead (see dev-docs/whitelabel-branch-workflow.md)"
    return 1
  fi

  local -a paths=()
  local line
  if [[ "$remote_sha" =~ ^0+$ ]]; then
    while IFS= read -r line; do
      [[ -n "$line" ]] && paths+=("$line")
    done < <(git -C "$ROOT" ls-tree -r --name-only "$local_sha" 2>/dev/null || true)
  else
    while IFS= read -r line; do
      [[ -n "$line" ]] && paths+=("$line")
    done < <(git -C "$ROOT" diff --name-only "$remote_sha" "$local_sha" 2>/dev/null || true)
  fi

  local p
  if [[ ${#paths[@]} -gt 0 ]]; then
    for p in "${paths[@]}"; do
      if public_path_blocked "$p"; then
        log_fail "refusing to push internal path to public remote '$remote': $p"
        return 1
      fi
    done
  fi

  log_ok "public push guard"
  return 0
}
