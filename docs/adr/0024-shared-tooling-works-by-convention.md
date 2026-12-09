# 24. Shared tooling works by convention, never by knowing a project

Date: 2026-12-08

## Status

Accepted, amended by [ADR 25](0025-deploy-released-apps-through-deploy-pull-requests.md).

## Context

Shared tooling is everything that works across projects: the CI planner,
the release and deploy tooling, the workflows, hk steps and the root task
templates. Most of it already follows one rule without saying so: it reads
a convention, never a list of projects.

- The planner builds one job per affected `test` task, not from a list of
  projects ([ADR 7](0007-one-ci-job-per-affected-project.md)).
- The release tooling finds apps from the directories in `apps/`
  ([ADR 23](0023-every-top-level-directory-in-apps-is-an-app.md)). It
  replaced a hand-kept list of released apps
  ([ADR 15](0015-list-released-apps-in-packages-toml.md)) that had to be
  edited for every new app and could drift from `apps/`.
- Projects get their checks by extending language templates
  ([ADR 6](0006-each-language-has-a-toolset-and-task-templates.md)), and
  release artefacts come from `build`, `binary` and `pages` tasks.

Because the rule was never written down, a plan can break it without
anyone noticing. The first spec for deployments
([#229](https://github.com/CallumKerson/monorepo-ci-lab/issues/229)) put
the shop's Cloudflare Workers, tokens and Pulumi login into the deploy bot
and the workflows. Every later app on another platform, such as AWS or
Google Cloud, would then have had to change shared code.

The rule is the lab's version of *convention over configuration*. Shared
tooling assumes a convention and acts on what it finds, so a project
needs no registration in a shared file. A project that departs from the
convention says so in its own files.

## Decision

Shared tooling depends only on conventions: task names (`test`, `build`,
`preview`), directory layout (`apps/`, `libs/`, `environments/`) and
manifest fields (versions, workspace members). It never names a
particular project, and it holds no language or platform detail that only
some projects need.

- **The test:** adding a project, or moving one to another language or
  platform, changes only that project's files and whatever shared
  template, toolset or library it opts into. No shared script, workflow,
  hk step or list changes.
- **Where specifics go:** in the project's own tasks and config. When
  several projects share a specific, it goes in a root task template they
  `extends`, a toolset they include, or a library they depend on. Projects
  opt in; shared tooling doesn't reach out.
- **Exceptions:** only where a tool or platform forces one. Examples are a
  GitHub action that must run as a workflow step, or an edge mise can't
  infer ([ADR 4](0004-declare-edges-mise-cannot-infer.md)). Each exception
  is keyed on a convention where possible (a `pages` task, not
  `pages-site`) and states its cost in the ADR or comment that adds it.
- **Planning:** every plan or spec that adds or changes shared tooling
  checks itself against this ADR before it is agreed.

## Consequences

- New projects, and new platforms for existing projects, cost no changes
  to shared tooling, so shared tooling stays small and its tests stay
  generic.
- A convention is an implicit contract, so it needs checking. Tooling
  should fail loudly when a project breaks a convention, as the planner
  does for a workspace project without a `test` task.
- Some specifics move into per-project tasks that repeat a little. A
  template or library is the fix once two projects share them, not
  shared tooling.
- Known exceptions today:
  - The release workflow's `pages` job runs `actions/deploy-pages`, which
    has to be a workflow step. It is keyed on the `pages` task, not on an
    app.
  - Declared edges in the root `.config/mise.toml` name projects, because
    mise has no per-project way to add them
    ([ADR 4](0004-declare-edges-mise-cannot-infer.md)).
- Known breaches to fix: the CodeQL job in `ci.yaml` finds Go through
  `apps/go-cli` instead of the Go toolset.

## Links

- [#240](https://github.com/CallumKerson/monorepo-ci-lab/issues/240):
  record this rule
- [#229](https://github.com/CallumKerson/monorepo-ci-lab/issues/229): the
  deployment spec, revised to follow it
