#!/bin/sh
# Install the pnpm workspace, one install at a time: mise runs every TS
# project's provider in parallel, and concurrent installs fail.
#
# A noclobber lock, not `mkdir`: Ubuntu 26.04's uutils mkdir can report
# success to two processes at once.
set -eu
lock=.cache/pnpm-install.lock
mkdir -p .cache
until (set -C; : > "$lock") 2>/dev/null; do
  sleep 0.2
done
trap 'rm -f "$lock"' EXIT INT TERM
pnpm install --frozen-lockfile --prefer-offline
