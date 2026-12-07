#!/usr/bin/env bash
# Waits until every older, unfinished main run of this workflow has finished, so main
# publishes :latest in merge order. Needs GH_TOKEN with actions: read.
set -euo pipefail

workflow_file="${WORKFLOW_FILE:-ci-arm64.yml}"
poll_seconds="${POLL_SECONDS:-20}"
limit_seconds="${LIMIT_SECONDS:-1800}"
runs_url="repos/$GITHUB_REPOSITORY/actions/workflows/$workflow_file/runs?branch=main&per_page=100"

older_unfinished_runs() {
  gh api "$runs_url" | jq -er --argjson own "$GITHUB_RUN_ID" \
    '[.workflow_runs[] | select(.id < $own and .status != "completed") | .id] | join(" ")'
}

failed_check="the run list (the last check did not succeed)"
waiting_for="$failed_check"

# A failed or unreadable check is never taken as clear: it is retried on the next poll.
is_clear() {
  local waiting
  if ! waiting="$(older_unfinished_runs)"; then
    waiting_for="$failed_check"
    return 1
  fi
  [[ -z "$waiting" ]] && return 0
  waiting_for="older main runs: $waiting"
  return 1
}

deadline=$(( $(date +%s) + limit_seconds ))
until is_clear; do
  if (( $(date +%s) >= deadline )); then
    echo "::error::Not pushing: still waiting after ${limit_seconds}s for $waiting_for"
    exit 1
  fi
  sleep "$poll_seconds"
done
