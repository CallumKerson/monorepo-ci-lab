# 11. Keep lint-only tools apart from project tools

Date: 2026-11-24

## Status

Accepted. `infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

Renovate bumps one tool at a time, and every bump selected all 22
projects. A tombi or hk bump can't break a type check or a test, and a uv
bump can't break the Rust projects, so most of that work was waste.

Measuring it showed how mise treats tools:

- Every resolved tool version is in every task's cache key, not only the
  tools the task runs, and nothing can leave one out.
- Tools in the root config reach every project's tasks and keys.
- The root config and `toolsets/` were outside every project, so a change
  to either selected everything.

## Decision

- Tools only hk runs (the file-local linters and hk itself, later
  osv-scanner too) live in `.config/mise/conf.d/lint.toml`. mise reads it
  as part of the root config, so hk and git hooks work everywhere, and it is in
  `affected_ignore`, so a bump selects no tier-2 jobs.
- CI's test jobs disable those tools (`MISE_DISABLE_TOOLS`, built from
  that file), so a bump leaves every task's cache key unchanged.
- `mise run lint --base` checks every file, not only the changed ones,
  when lint tooling or a lint config changes, so a new finding in an
  untouched file can't reach `main`.
- Only tools both hk and project tasks run stay in the root config: just
  oxlint.

## Consequences

| Bump | Projects selected, before | After |
| --- | --- | --- |
| tombi or hk | 22 | 0; tier 1 checks every file |
| uv | 22 | the Python projects, `scripts` and `release` |
| golangci-lint | 22 | the Go projects |
| pnpm | 22 | the TypeScript projects and pulumi-py |
| oxlint | 22 | 22 |

- An oxlint bump still runs everything.
- A new lint-only tool goes in `lint.toml`; a tool any project task runs
  goes in a toolset ([ADR 6](0006-each-language-has-a-toolset-and-task-templates.md)).

## Links

- [REPORT.md: Tool bumps](../REPORT.md#tool-bumps)
- [docs/CONTRIBUTING.md: Tools](../CONTRIBUTING.md#tools)
- [#45](https://github.com/CallumKerson/monorepo-ci-lab/pull/45): select
  only the projects a tool bump affects
