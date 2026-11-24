#!/bin/sh
# Install the pnpm workspace, one install at a time.
#
# Every TypeScript project has a [deps.pnpm] provider that installs the whole
# workspace, and mise runs the providers of a run's projects in parallel.
# Concurrent pnpm installs into one workspace fail ("Failed to write shim
# file"), so each waits for a lock file first. The providers' timeout ends a
# wait on a lock left by a killed run.
#
# The lock is created by the shell with noclobber, which opens the file with
# O_EXCL, so exactly one process creates it. Not `mkdir`: the mkdir in
# Ubuntu 26.04 (uutils coreutils 0.10) often reports success to two processes
# creating the same directory at once.
set -eu
lock=.cache/pnpm-install.lock
mkdir -p .cache
until (set -C; : > "$lock") 2>/dev/null; do
  sleep 0.2
done
trap 'rm -f "$lock"' EXIT INT TERM
pnpm install --frozen-lockfile --prefer-offline
