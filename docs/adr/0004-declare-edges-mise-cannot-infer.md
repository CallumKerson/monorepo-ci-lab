# 4. Declare the edges mise can't infer

Date: 2026-11-23

## Status

Accepted. `infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

mise builds its project graph from the workspace manifests: uv's
`[tool.uv.sources]`, pnpm's `workspace:` dependencies, Cargo `path`
dependencies and, since mise 2026.12.1, Go `require` lines. Some
dependencies are in no manifest:

- `infra/pulumi-py` packages the Lambda handlers in `apps/ts-lambda` and
  `apps/py-lambda`, and its tests read their source files. That edge
  crosses languages.
- The shop client's tests read the API's `routes.json` contract.
- Every TypeScript project extends `tsconfig.base.json`, which isn't a
  manifest.

Without an edge, a change to the upstream project doesn't select the
dependent, and CI skips a project the change can break.

## Decision

Edges mise can't infer are declared in the root `.config/mise.toml`, under
`[monorepo.projects."<id>"]`, with `depends_add`. Each one comes with a
scenario that breaks the upstream project in a way only the dependent's
checks notice ([ADR 3](0003-prove-every-shortcut-with-a-scenario.md)).

When the dependent reads the upstream project's files in a test, and the
upstream project has no `typecheck` task (such as a Rust crate), the files
also go in the dependent task's `sources`. Otherwise its cache key doesn't
change with them.

## Consequences

- The graph covers every real dependency, so `--affected` selection is
  right, and releases built on the same graph are too (ADR 14).
- A declared edge depends on someone noticing the dependency. A missing
  one fails silently: CI passes without checking the dependent.
- `docs/CONTRIBUTING.md` explains how to declare an edge and prove it.
- Edges that mise later learned to infer were removed: go-cli on
  go-common, once Go `require` lines counted (#152).

## Links

- [REPORT.md: Declared edges](../REPORT.md#declared-edges)
- [a765164](https://github.com/CallumKerson/monorepo-ci-lab/commit/a765164):
  explain declaring cross-language edges
- [#152](https://github.com/CallumKerson/monorepo-ci-lab/pull/152): drop
  the edges mise 2026.12.1 infers
