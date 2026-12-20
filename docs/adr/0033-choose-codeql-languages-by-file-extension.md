# 33. Choose CodeQL languages by file extension

Date: 2026-12-10

## Status

Accepted, amended by [ADR 40](0040-plan-ci-with-the-affected-action.md). Amends
[ADR 27](0027-run-codeql-only-for-toolchains-whose-code-changed.md).

## Context

[ADR 27](0027-run-codeql-only-for-toolchains-whose-code-changed.md)
scanned the languages of the toolchains pinned by each affected project
with a changed file inside it. The planner ran `mise config ls` for each
such project and mapped its tools to languages, so any changed file in a
project counted as code. #270, a Renovate uv bump that only changed
`uv_build` in six `pyproject.toml` files, ran CodeQL Python. And a source
file outside every project, such as the planner itself, never got a scan.

Go's autobuild also needed a script, `toolchain-path.sh`, to put the
toolset's Go on `PATH`, and a `toolchain` field in each CodeQL matrix
entry to tell the job which.

## Decision

- The planner maps the changed files' extensions to languages: `.py` and
  `.pyi` to `python`, `.rs` to `rust`, `.go` to `go`, and `.js`, `.jsx`,
  `.mjs`, `.cjs`, `.ts`, `.tsx`, `.mts` and `.cts` to
  `javascript-typescript`. Any extension not listed starts no scan. A
  changed workflow or action still adds `actions`. Where the file is, in
  a project or not, doesn't matter.
- The changed files are the same as under ADR 27: from the merge base on
  a pull request, from the push's `before` on `main`, and every file on
  a full run without one, so a full run scans every language.
- Go's job loads its toolset as mise's global config
  (`MISE_GLOBAL_CONFIG_FILE`), mise-action installs only its Go, and
  autobuild finds Go through mise. The script and the `toolchain` field
  are gone.

Keeping the tool-based scheme and ignoring manifest files was considered,
but it would still miss source files outside every project and keep a
`mise config ls` per project and the tool-to-language table.

## Consequences

- A manifest-only change, such as a build backend bump, scans nothing;
  the audits ([ADR 19](0019-audit-through-hk-and-report-to-code-scanning.md))
  cover dependencies. Root config, toolsets and lockfiles still scan
  nothing.
- A source file outside every project, such as `.github/scripts/ci_plan.py`,
  now scans its language.
- The planner no longer reads any project's config, so it runs no `mise`
  command per project.
- A change to only files with an extension not listed scans nothing; a
  new source extension needs adding to the planner's table.

## Links

- [ADR 27](0027-run-codeql-only-for-toolchains-whose-code-changed.md): run
  CodeQL only for toolchains whose code changed
- [#270](https://github.com/CallumKerson/monorepo-ci-lab/pull/270): a
  manifest-only bump that scanned Python
- [#276](https://github.com/CallumKerson/monorepo-ci-lab/issues/276):
  choose CodeQL languages by extension and plan in one step
