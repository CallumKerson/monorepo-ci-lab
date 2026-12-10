# 20. Run CodeQL only for the languages a change affects

Date: 2026-12-03

## Status

Accepted, amended by [ADR 27](0027-run-codeql-only-for-toolchains-whose-code-changed.md)
and [ADR 32](0032-release-without-a-merge-queue-and-call-github-through-gh.md).

## Context

CodeQL reads the repository's own code, where the audits
([ADR 19](0019-audit-through-hk-and-report-to-code-scanning.md)) read its
dependencies, and a planted-flaw comparison showed they find different
things. GitHub's default setup scanned all five languages on every pull
request, a docs-only one included: about 5 minutes of runner time each,
with no affected selection.

## Decision

CI's `codeql` job runs CodeQL itself, one matrix entry per language the
change affects:

- The planner reads each affected project's config files, toolsets
  included, and maps the tools they pin to languages: `python`, `node`
  (`javascript-typescript`), `rust` and `go`. A changed workflow or action
  adds `actions`.
- Pushes to `main` and the weekly refresh scan every language.
- Every language uses build mode `none`, except Go, which has none and
  uses `autobuild` with the toolset's Go.
- Default setup is off, since code scanning rejects a CodeQL workflow's
  uploads while it is on.
- The job isn't part of `ci-ok` and doesn't run in the merge queue.

## Consequences

- A docs-only change runs no CodeQL job.
- A pull request uploads nothing for a language it skips, so `main`'s
  analysis stands.
- CodeQL doesn't model a Lambda event as untrusted input, so it missed
  the planted Python and TypeScript injections.

## Links

- [REPORT.md: Compared with CodeQL](../REPORT.md#compared-with-codeql) and
  [CodeQL in CI](../REPORT.md#codeql-in-ci)
- [#159](https://github.com/CallumKerson/monorepo-ci-lab/pull/159): run
  CodeQL in CI for the languages a change affects
