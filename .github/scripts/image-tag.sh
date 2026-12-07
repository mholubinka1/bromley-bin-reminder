#!/usr/bin/env bash
# Prints the Docker image tag a build of the given branch publishes.
# :latest is reserved for main, which Watchtower deploys to production.
set -euo pipefail

branch="${1:?usage: image-tag.sh <branch-name>}"

case "$branch" in
  main) echo "latest" ;;
  dependabot/*) echo "dependabot" ;;
  *) echo "dev" ;;
esac
