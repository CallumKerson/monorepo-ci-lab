# 37. The deploy bot plans each Deployment stage

Date: 2026-12-11

## Status

Accepted. Amends
[ADR 36](0036-cache-tasks-per-project-and-preview-only-changed-deployments.md).

## Context

ADR 36 has one reusable `deployment.yaml` run a Deployment's stage, with
the stage picking the GitHub environment, the task, the secrets profile
and the follow-up jobs. It doesn't say where that choice is made. It was
made in `deployment.yaml`, as expressions over the stage and the app's
kind, and nothing tested them.

The same rules were also written elsewhere. The GitHub environment's name,
`<app>-<environment>[-preview]`, appeared in the workflow, twice in
`deploy.py` and in `setup.py`. Whether an app has a preview environment
was `kind != 'pages'` in the workflow but "has a `preview` task" in setup,
so a Pages app with a `preview` task would get a preview environment that
its previews never used. `deploy.yaml` and `preview.yaml` also each passed
the same six fields on to `deployment.yaml`.

## Decision

- **The deploy bot plans the stage.** `//deploy:changed` and
  `//deploy:list` take the stage (`preview`, `deploy` or `drift`), and
  each matrix entry carries the Deployment and every choice the stage
  makes: `github_environment`, `task`, `secrets`, `if_present`,
  `is_deployment`, and which of the `pages`, `smoke`, `comment`, `promote`
  and `report` jobs or steps run. `stage_plan` in `deploy.py` is the one
  place this is decided, and one table-driven test covers each stage of
  each kind of app.
- **`deployment.yaml` has one input**, `deployment`: the matrix entry as
  JSON, passed as `toJSON(matrix)`. Its jobs and steps only read fields,
  such as `fromJSON(inputs.deployment).task`. A new field changes only
  `deploy.py`.
- **One rule for preview environments.** An app has one when it has a
  `preview` task (`App.previews`), in setup and in the workflow alike.
- `github_environment` in `deploy.py` is the only place the naming rule
  is written.

## Consequences

- The Actions UI shows one JSON input rather than six fields. Matrix jobs
  are still named by app and environment.
- A Pages app's deploy builds its site in the same step as any other
  app's task, so it gets the job's `GITHUB_TOKEN` too, as other tasks do.
- The stage reported in a failure issue (`smoke` or `promote`) still
  comes from job results in the workflow, as only the run knows it.

## Links

- Issue #293, which builds on #292's `App`.
