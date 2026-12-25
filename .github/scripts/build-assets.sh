#!/usr/bin/env bash
# Runs the `build` and `binary` tasks of the app at $1, in the checkout it's
# called from, and moves what each leaves in the app's dist/ to $2. Writes
# `assets` (whether there are any files) and `binary` (whether there are
# binaries to sign) to $GITHUB_OUTPUT.
set -euo pipefail

root=$1 out=$2
assets=false binary=false
tasks=$(mise tasks ls --all --json | jq -r '.[].name')
mkdir -p "$out"

for task in build binary; do
	grep -qxF "//$root:$task" <<<"$tasks" || continue
	mise run -q "//$root:$task"
	mv "$root"/dist/* "$out"
	assets=true
	if [ "$task" = binary ]; then binary=true; fi
done

printf 'assets=%s\nbinary=%s\n' "$assets" "$binary" >>"$GITHUB_OUTPUT"
