# 21. Libraries are shared, apps are not

Date: 2026-12-03

## Status

Accepted, amended by [ADR 39](0039-the-release-and-deploy-tooling-share-a-conventions-library.md). `infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

Shared code is meant to live in `libs/` and apps in `apps/`. But a pnpm
`workspace:*`, a uv `{ workspace = true }`, a Cargo `path` or a Go
`require` can import one app into another just as easily as a library,
and nothing stopped it. An app that other projects depend on can't change
or ship on its own, and its releases would cascade into theirs.

## Decision

No project's workspace manifest may depend on an app, except a part of
its own app group ([ADR 10](0010-a-polyglot-app-is-an-app-group.md)).

hk's `project_boundaries` step enforces it, before each commit and in
CI's lint job. It reads the manifest edges in `mise tasks graph --json`,
so one check covers all four ecosystems and needs no toolchain. Its logic
lives in `.config/hk/scripts/project-boundaries.sh`, which shellcheck
lints.

## Consequences

- Code two apps need moves into a library.
- Edges declared in mise config rather than a manifest, such as
  `infra/pulumi-py` packaging the Lambda apps it deploys, aren't checked:
  they are deliberate.
- The check depends on mise's graph, so it sees exactly the edges
  `--affected` and releases use.

## Links

- [docs/architecture.md](../architecture.md)
- [#164](https://github.com/CallumKerson/monorepo-ci-lab/pull/164): stop
  projects depending on apps
- [#165](https://github.com/CallumKerson/monorepo-ci-lab/pull/165): move
  the check into a script
