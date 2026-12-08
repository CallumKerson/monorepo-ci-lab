# 12. `ci-ok` is the only required check, and fails closed

Date: 2026-11-24

## Status

Accepted.

## Context

With one job per affected project
([ADR 7](0007-one-ci-job-per-affected-project.md)), the set of jobs
changes with every pull request, so branch protection can't require them
by name. Skipped jobs also post check runs, and GitHub counts a skipped
required check as passing.

The planner itself decides what gets checked, which makes it a single
point of failure. It lived in `scripts/`, a project of its own, so a
change to it selected only its unit tests, and the pull request's plan ran
the new planner on that one-project diff. A planner change that dropped
jobs would pass its own pull request, and every later pull request would
silently get fewer jobs.

## Decision

- `ci-ok` always runs, and is the only required check. It fails unless
  plan and lint succeeded, and the test jobs succeeded, or were skipped
  because the plan selected no projects. A skipped test job when projects
  were selected fails it.
- The planner lives in `.github/scripts/`, with the workflows. That
  directory belongs to no project, so a planner change selects every
  project, as a workflow change does, and the pull request runs the new
  planner over all of them. Its unit tests run at the start of every plan
  job.
- The plan fails when a project from a workspace manifest has no `test`
  task, such as a project in a new top-level directory that no
  `config_roots` glob matches.
- Workflow steps stay short: logic lives in `.github/scripts`, local
  actions or mise tasks, where it can be linted and tested, not in YAML.
  The release workflow followed the same rule from #102.

## Consequences

- A broken `if:` or plan output fails the pull request instead of merging
  it untested.
- A new project without a `test` task fails CI rather than going
  unchecked.
- This guards against mistakes, not malice: a pull request can edit the
  workflow itself. A real repository should add review of `.github/`
  changes (CODEOWNERS) or an organisation ruleset's required workflow.
- The audit, CodeQL and Scenarios workflows report outside `ci-ok`, so
  their findings don't block a merge.

## Links

- [REPORT.md: How the pipeline works](../REPORT.md#how-the-pipeline-works)
- [#47](https://github.com/CallumKerson/monorepo-ci-lab/pull/47): move the
  CI planner into `.github/scripts`
- [#48](https://github.com/CallumKerson/monorepo-ci-lab/pull/48): fail
  `ci-ok` when test jobs skip despite a selection
- [#50](https://github.com/CallumKerson/monorepo-ci-lab/pull/50): fail the
  plan when a workspace project has no test task
