# 27. Run CodeQL only for toolchains whose code changed

Date: 2026-12-09

## Status

Accepted, amended by [ADR 33](0033-choose-codeql-languages-by-file-extension.md).
Amends [ADR 20](0020-run-codeql-for-affected-languages.md).

## Context

[ADR 20](0020-run-codeql-for-affected-languages.md) scanned a language
whenever any affected project pinned its toolchain. A file outside every
project affects every project
([ADR 13](0013-files-outside-every-project-select-everything.md)), so a
pull request that only deleted a workflow (#258) scanned all five
languages, and so did a toolset bump or a root config change. A lockfile
change scanned the language of every project whose locked dependencies
moved, though its code was the same and the audits
([ADR 19](0019-audit-through-hk-and-report-to-code-scanning.md)) cover
dependencies. And every push to `main` is a full run, so it scanned every
language, whatever it changed.

CodeQL reads code, so only a change to code can change what it finds.
mise's `changed-path` reason would say which projects' own files changed,
but mise drops it when a file outside every project changed too: a pull
request changing a workflow and Go code reports no `changed-path` for the
Go project, and a full run reports none at all.

## Decision

- A project adds its toolchains' languages only when it is affected and a
  changed file lies inside its directory. The planner reads the changed
  files itself (`git diff --name-only`, from the same merge base as
  mise). Root config, toolsets, lockfiles and dependencies alone add no
  language; a changed workflow or action still adds `actions`.
- A push to `main` still tests everything, but scans only what the push
  changed: the plan job passes the push's `before` commit to the planner
  as `--changes-base`. When that is all zeros or not in the clone, it
  scans every language.
- The weekly refresh and a manual full run scan every language, as
  before.

## Consequences

- A workflow-only change scans only `actions`; a root config, toolset or
  lockfile change scans nothing.
- A release pull request scans the languages of the manifests it bumps,
  and a Deploy pull request scans the language of `environments`, whose
  `test` is Python.
- A language that no change touches keeps its last analysis on `main`
  until the weekly refresh, so a new CodeQL query, or a toolchain bump
  that changes what CodeQL sees, waits for it.

## Links

- [ADR 20](0020-run-codeql-for-affected-languages.md): run CodeQL only for
  the languages a change affects
- [#258](https://github.com/CallumKerson/monorepo-ci-lab/pull/258): a
  workflow-only change that scanned every language
