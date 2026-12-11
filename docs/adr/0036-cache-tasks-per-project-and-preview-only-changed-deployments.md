# 36. Cache tasks per project, and preview only when a Deployment changes

Date: 2026-12-10

## Status

Accepted. Amends [ADR 5](0005-share-the-task-cache-from-main.md),
[ADR 25](0025-deploy-released-apps-through-deploy-pull-requests.md) and
[ADR 34](0034-keep-one-cache-entry-per-key-prefix-on-main.md). Amended by
[ADR 37](0037-the-deploy-bot-plans-each-deployment-stage.md).

## Context

The 7 workflows and 3 local actions had grown to 1,402 lines, most of it
repeated blocks and machinery a different layout makes unnecessary:

- **The task cache was merged across jobs.** Each test job on `main`
  uploaded the entries it wrote or used as an artifact, and `ci-ok`
  restored the previous cache, downloaded every artifact, merged, pruned
  and saved one repository-wide entry. That took a marker file, a
  `find -newer` copy, a whole action and a checkout in `ci-ok`, and its
  `mise-tasks-<sha>-…` keys had no `/`, so prune-caches never pruned them
  ([ADR 34](0034-keep-one-cache-entry-per-key-prefix-on-main.md)).
- **Every pull request ran a preview plan job** that almost always found
  no changed Deployment, and `ci-ok` needed a four-way `case` over the
  preview's result and outputs to tell "nothing to preview" from
  "broken".
- **Three workflows ran the same job.** The deploy, drift and preview jobs
  each checked out, installed mise, added a worktree of the release tag
  and ran an app task in a GitHub environment under the Deployment's
  concurrency group, then ran a follow-up job.
- **Audit ran three jobs** for three SARIF categories, each installing
  the same linters.

## Decision

- **Each project has its own task cache.** A test job restores
  `mise-tasks-<project-key>/`, and on `main` prunes it with
  `mise cache prune` (14 days, as before) and saves
  `mise-tasks-<project-key>/<sha>-<run>-<attempt>`. The planner's
  `project-key` is the project's path with `:` for `/` (`apps:shop`), so
  `apps/shop`'s prefix never matches `apps/shop/web`'s; `:` can't appear
  in a project's path, as it ends one in a task name. The prefix ends in
  `/`, so prune-caches keeps one entry per project. Nothing is merged, and
  `ci-ok` neither checks out nor saves.
- **CI previews only when a `deployment.toml` changes.** The plan job
  outputs `preview`, true on a pull request whose changes from the merge
  base include `environments/*/*/deployment.toml` (every file, on a full
  run), and `ci.yaml` calls `preview.yaml` only then. `ci-ok` checks every
  needed job's result in one comparison: plan and lint succeeded; tests
  succeeded, or skipped because the plan selected nothing; the preview
  succeeded when `preview` is true, and skipped otherwise.
- **One reusable `deployment.yaml` runs a Deployment's stage**: `preview`,
  `deploy` or `drift`. The stage picks the GitHub environment, the task,
  the secrets profile and the follow-up jobs: a comment for a preview,
  promotion then a report for a deploy, a report for a drift check.
  `deploy.yaml` has one plan job: the changed Deployments on a push, those
  with a `drift` task otherwise.
- **Permissions stay per job.** A called workflow's job permissions are
  fixed and can't exceed its caller's, so each caller of `deployment.yaml`
  grants the union of its jobs' (`pages`, `pull-requests` and `issues`
  among them), and each job declares only its own. The `run` job, which
  runs the app's tasks and, on a preview, the pull request's own
  `//deploy:*` tooling, declares only `contents: read` and
  `id-token: write`. A Pages app's deploy is a `pages` job of its own,
  with `pages: write`, which deploys the site `run` built and then runs
  the app's `smoke` task, as the deploy job did before.
- **One audit job** runs the three audit tasks in turn
  (`--continue-on-error`) and uploads the three SARIF files under the same
  three categories. It saves the tool cache `mise-v6-lint/` and the
  reports under one prefix, `mise-audit/`.
- **One local `setup-mise` action** holds mise-action's pin, mise's
  version and the shared inputs; each job passes only its cache settings.

## Consequences

- The workflows and actions are about 1,130 lines, and mise's version and
  mise-action's pin each live in one place.
- A pull request restores each project's newest task cache from `main`,
  not one shared one; an entry several projects use is stored once per
  project, which is small (the task cache is under 1 MB in all).
- Until a project's job has run on `main` with this layout, its pull
  requests find no task cache and run its tasks in full.
- A docs-only pull request starts no preview jobs. The preview waits for
  the plan job, about 15 s, before starting.
- Previews and drift checks never hold `pages: write`. A Pages app's
  deploy takes two jobs, so it sets up mise and checks out the release
  twice.
- Code scanning sees the audit categories from one job, so the per-matrix
  configurations it had on `main` stop receiving analyses.

## Links

- [#279](https://github.com/CallumKerson/monorepo-ci-lab/issues/279):
  one Deployment workflow, one setup action and a task cache per project
- [REPORT.md: Caching](../REPORT.md#caching) and
  [Cache budget](../REPORT.md#cache-budget)
