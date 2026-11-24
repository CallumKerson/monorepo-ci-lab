#!/bin/sh
# Install the pnpm workspace, one install at a time.
#
# Every TypeScript project has a [deps.pnpm] provider that installs the whole
# workspace, and mise runs the providers of a run's projects in parallel.
# Concurrent pnpm installs into one workspace fail ("Failed to write shim
# file"), so each waits for a lock directory first. mkdir is atomic and
# portable; the providers' timeout ends a wait on a lock left by a killed run.
set -eu
lock=.cache/pnpm-install.lock
mkdir -p .cache
until mkdir "$lock" 2>/dev/null; do
  sleep 0.2
done
trap 'rmdir "$lock"' EXIT INT TERM
pnpm install --frozen-lockfile --prefer-offline
