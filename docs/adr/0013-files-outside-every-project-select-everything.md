# 13. A file outside every project selects everything, unless ignored

Date: 2026-11-24

## Status

Accepted.

## Context

`--affected` treats a changed file that belongs to no project as
repository-wide, and selects every project. For the root mise config or a
workflow, that is the right answer: anything might depend on them. But
editing the root README started all 17 test jobs, and so did the
`LICENSE`, the Renovate config and the root workspace manifests. Each job
restored its results from the task cache, but still spent runner time on
checkout, tools and cache restores.

## Decision

- By default a file outside every project still selects everything. It is
  the safe answer, and a new shared file starts out covered.
- A file no tier-2 task reads goes in `[monorepo].affected_ignore`, so a
  change to it selects nothing: `docs/**`, the root `README.md` and
  `LICENSE`, the Renovate config, the lint-only tools and the configs of
  linters only hk runs.
- A file some projects read that isn't a workspace manifest becomes a
  task-less project of one file, which those projects depend on, as
  `tsconfig.base.json` is (`custom:root-tsconfig`).
- A README inside a project belongs to that project. Editing one starts
  the project's and its dependents' jobs, which restore every result from
  the task cache. That cost is accepted.

Before mise 2026.12.1, each ignored file was a task-less project of its
own (`custom:readme`, `custom:license`, `custom:renovate`, and one per
root manifest). mise then added `affected_ignore` and per-language
selection for root manifests, and those projects went (#152).

## Consequences

- A docs, README or licence change costs only the lint job.
- A file wrongly added to `affected_ignore` skips checks silently, so a
  task that reads an ignored file (a doctest, `include_str!`, package
  metadata) must list it in its `sources`.
- Measurement output goes inside a project or an ignored directory
  (`docs/results/`), so re-measuring doesn't run everything.
- Changes to `.github/` or the root mise config still run everything.

## Links

- [docs/CONTRIBUTING.md: New projects](../CONTRIBUTING.md#new-projects)
- [#49](https://github.com/CallumKerson/monorepo-ci-lab/pull/49),
  [#84](https://github.com/CallumKerson/monorepo-ci-lab/pull/84): the root
  README and LICENSE as one-file projects
- [#139](https://github.com/CallumKerson/monorepo-ci-lab/pull/139): select
  only a language's projects for its root workspace files
- [#152](https://github.com/CallumKerson/monorepo-ci-lab/pull/152):
  replace them with `affected_ignore`
