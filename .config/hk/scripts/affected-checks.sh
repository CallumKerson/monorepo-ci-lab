#!/usr/bin/env bash
# Type checks and project lints (CI's tier 2 checks, without the tests) for
# the projects the branch changes since it left the default branch, and the
# projects that depend on them. The task cache makes a repeat push quick.
set -euo pipefail
base=$(git merge-base origin/main HEAD)
exec mise run --affected --affected-base "$base" --affected-head HEAD typecheck ::: lint
