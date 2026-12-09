# 17. Pin every dependency exactly, and bump it with Renovate

Date: 2026-12-01

## Status

Accepted. Amended by
[ADR 30](0030-lock-every-tool-in-one-root-lock-file.md).

## Context

The lab's results only mean something if a run can be repeated with the
same tools and packages, and the pipeline also has to show what keeping
them current costs. Tools were already pinned in mise, GitHub Actions by
commit SHA and Go modules exactly, but Python, TypeScript and Rust
dependencies used ranges.

## Decision

- Every dependency, production and dev, is pinned to an exact version,
  in every language.
- Renovate keeps them current, extending the shared public preset
  `CallumKerson/renovate-config`, with `rangeStrategy: "pin"` so updates
  stay exact. The repository's config adds `toolsets/*.toml` to the mise
  manager's files, which it doesn't read on its own.
- Lock file maintenance is off. It rewrites every lockfile at once, which
  selects every project's CI job for a change nobody asked for.
  Dependencies still update through their own pull requests.

## Consequences

- Each bump is its own pull request, which selects only the projects that
  use what changed ([ADR 11](0011-keep-lint-only-tools-apart.md)), so the
  steady stream of Renovate pull requests is a real test of selection.
- Bumps can break the scenarios, whose mutations edit pinned lines (#196).
- mise lock files waited for Renovate to keep them current for this
  layout; [ADR 30](0030-lock-every-tool-in-one-root-lock-file.md) adopts
  them.

## Links

- [#87](https://github.com/CallumKerson/monorepo-ci-lab/pull/87): add the
  Renovate config
- [#134](https://github.com/CallumKerson/monorepo-ci-lab/pull/134): pin
  every dependency to an exact version
- [#167](https://github.com/CallumKerson/monorepo-ci-lab/pull/167):
  disable lock file maintenance
- [#181](https://github.com/CallumKerson/monorepo-ci-lab/issues/181):
  adopt mise lock files once Renovate supports them
