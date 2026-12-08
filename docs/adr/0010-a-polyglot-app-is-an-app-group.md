# 10. A polyglot app is an app group

Date: 2026-11-24

## Status

Accepted.

## Context

Some apps are made of several parts: a backend, a UI and a library only
that app uses, possibly in different languages. Each part needs its own
toolchain, tasks and workspace membership, but they ship and are tested as
one app, and they still use the repository-wide libraries in `libs/`.

mise has no notion of a group of projects.

## Decision

A multi-part app is an app group: a directory in `apps/` whose
components are ordinary projects one level down, each with its own
`.config/mise.toml`. `apps/shop` is one: a Rust API, a TypeScript client
library and a TypeScript UI.

- The group is declared in the root config as a `custom:` project rooted
  at its directory, which depends on its components. Its own config
  belongs to it, and a change to any component selects it.
- The group's config has a `test` task that depends on every component's
  `test`. CI gives the whole app one job, since the planner drops the
  components' jobs ([ADR 7](0007-one-ci-job-per-affected-project.md)).
- The group's config holds `[env]` the whole app shares. Every variable it
  sets is listed in the root's `task_config.global_env`, so it reaches the
  components' cache keys. hk's `group_env` step fails when one is missing.
- Toolchains stay in the components, not the group: components inherit
  the group's `[tools]`, which would put every toolchain in every
  component's job and cache key.

## Consequences

- An app of any mix of languages tests and (later) releases as one unit.
- Adding a group takes several steps, listed in `docs/CONTRIBUTING.md`:
  a `config_roots` glob of `apps/<app>/[!.]*` (with `*`, the group's own
  `.config` becomes a project), the `custom:` declaration, nextest profiles
  named after each crate.
- Trying it found seven mise edge cases, all recorded in the report. The
  first fix for group `[env]` listed the group config in every template's
  sources, and was replaced by `global_env` (#173).
- A component reading another component's files still needs both a
  declared edge and an entry in its `sources`
  ([ADR 4](0004-declare-edges-mise-cannot-infer.md)).

## Links

- [REPORT.md: App groups](../REPORT.md#app-groups)
- [docs/CONTRIBUTING.md: App groups](../CONTRIBUTING.md#app-groups)
- [#44](https://github.com/CallumKerson/monorepo-ci-lab/pull/44): add the
  shop app
- [#173](https://github.com/CallumKerson/monorepo-ci-lab/pull/173): key
  app group env with `task_config.global_env`
