# 15. List released apps in `release/packages.toml`

Date: 2026-11-27

## Status

Superseded by [ADR 23](0023-every-top-level-directory-in-apps-is-an-app.md).
`infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

The release tooling ([ADR 14](0014-release-each-app-through-its-own-release-pull-request.md))
needs to know which projects are released on their own. Libraries are
not, and apps are. `infra/pulumi-py`, the Pulumi program that deploys the
Lambda apps, is released too, but lives outside `apps/`.

## Decision

`release/packages.toml` lists each released project as
`<tag name> = "<project root>"`. Libraries need no entry: an app's
release covers the projects it depends on.

## Consequences

- Releasing is explicit: nothing is released unless it is listed, and a
  project outside `apps/` can be released.
- A new app has to be registered by hand, and the list can drift from
  `apps/`.

## Links

- [#52](https://github.com/CallumKerson/monorepo-ci-lab/pull/52): release
  apps through a release pull request with git-cliff
