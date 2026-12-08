# 6. Each language has a toolset and task templates

Date: 2026-11-24

## Status

Accepted. `infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

At first every tool was pinned in the root `mise.toml`, and the CI planner
mapped each ecosystem to the tools its jobs had to install. The tool list
lived in two places, and every job installed tools for languages it never
ran. Each project also needed the same type check, lint and test tasks as
the other projects in its language.

## Decision

- Each language's tools go in its file in `toolsets/` (`python.toml`,
  `node.toml`, `go.toml`, `rust.toml`), and each project's
  `.config/mise.toml` includes its language's file. A toolset includes no
  other file.
- `mise run` installs the tools of every project whose tasks it runs, and
  no others. CI keeps no tool lists.
- Shared tasks are templates in the root `.config/mise.toml` (`py:test`,
  `ts:lint`, `go:binary` and so on), and projects extend them
  (`extends = "py:test"`).

## Consequences

- A job installs only what its project needs: pulumi-py's job gets Node
  too, because its checks run ts-lambda's type check first.
- A tool bump in a toolset selects only the projects that include it.
  Until mise 2026.12.1 that needed a task-less project per toolset file
  and eight declared edges (#45); now mise selects the including projects
  itself (#152).
- mise-action runs with `monorepo: false`, so it installs only the root's
  tools, which are lazy, and still saves the tool cache that `mise run`
  fills.
- Renovate's mise manager doesn't read `toolsets/` on its own, so the
  Renovate config adds it to `managerFilePatterns`.
- A new project picks a toolset and extends templates; it doesn't define
  its own checks.

## Links

- [docs/CONTRIBUTING.md: Tools](../CONTRIBUTING.md#tools)
- [REPORT.md: Tool bumps](../REPORT.md#tool-bumps)
- [#16](https://github.com/CallumKerson/monorepo-ci-lab/pull/16): give
  each project its own toolset and install tools per task
- [#45](https://github.com/CallumKerson/monorepo-ci-lab/pull/45),
  [#152](https://github.com/CallumKerson/monorepo-ci-lab/pull/152): select
  only the projects a toolset bump affects
