# 25. Deploy released apps through Deploy pull requests

Date: 2026-12-08

## Status

Accepted. Amends [ADR 24](0024-shared-tooling-works-by-convention.md).

## Context

Apps were released but not deployed, except pages-site, which the release
workflow pushed straight to GitHub Pages the moment it was released. Nothing
could run an app in more than one environment, show what a deployment would
change before it happened, promote a tested version from staging to
production, or roll one back. The only infrastructure code,
`infra/pulumi-py`, deployed nothing and sat outside every app.

The lab needed real deployments, GitOps style, built the way the rest of the
lab is: small layers, every selection shortcut proven by a scenario
([ADR 3](0003-prove-every-shortcut-with-a-scenario.md)), and shared tooling
that knows only conventions
([ADR 24](0024-shared-tooling-works-by-convention.md)). The shop, a Rust API
and a Vite web app, was the first app to deploy, to Cloudflare Workers on
the free plan, with Pulumi for its infrastructure.

The options considered for where infrastructure lives were a separate
infrastructure project per platform, as `infra/pulumi-py` was, or a
component of each app. For how deploys are triggered: on release, on merge
to `main`, or through pull requests that change a pinned version.

## Decision

### Infrastructure is part of the app

- A deployable app's Pulumi program is a component of its app group
  ([ADR 10](0010-a-polyglot-app-is-an-app-group.md)), released with it. The
  shop gains `apps/shop/infra` (Python), so the group has three languages.
  The component never builds the app's bundles: it deploys the ones attached
  to the release ([ADR 18](0018-versions-live-in-manifests-and-releases-make-tags.md)).
- Shared Pulumi code for Workers is a library, `libs/cloudflare-worker`,
  never released on its own; a change to it releases every app that uses it
  ([ADR 14](0014-release-each-app-through-its-own-release-pull-request.md)).
  Its component publishes a version of an existing Worker and deploys it at
  100%. It never declares a `Worker` or `workers.dev` subdomain resource:
  the app's `setup` creates the Workers once, so per-Worker tokens keep
  working and `destroy` can't delete a Worker.
- `infra/pulumi-py` is removed.

### Environments are data

- `environments/environments.toml` lists the environments in order
  (`staging`, `production`) with their defaults: `auto_merge` and the
  branches that may deploy.
- Each Deployment is one directory, `environments/<environment>/<app>/`,
  with a `deployment.toml` pinning a released `version` (and optional
  overrides, such as `auto_merge`) and, for a Pulumi app, its stack config
  `Pulumi.<environment>.yaml`, whose secrets Pulumi Cloud encrypts. An
  app's Chain is the environments in `order` where it has a directory.
- `environments/` is one project, `custom:environments`, whose `test` runs
  the deploy bot's `check`. It has no edge to any app: a Deployment changes
  when its pin does, never when the app's code does.

### The flow

- An app is deployable when it has `preview` and `deploy` tasks, or a
  `pages` task. `smoke`, `setup` and `drift` are optional. Pulumi apps
  extend the root templates `pulumi:setup`, `pulumi:preview`,
  `pulumi:deploy` and `pulumi:drift`.
- Every change to a Deployment is a Deploy pull request,
  `chore(deploy): <app> v<version> to <environment>` on branch
  `deploy/<environment>/<app>`, changing one line: the pin. Its description
  holds the release notes of every version it would ship.
- Once a release's assets are attached, the release workflow runs the bot's
  `open`, which opens or force-updates the Deploy pull request for the first
  environment in the app's Chain, with auto-merge on where the Deployment's
  `auto_merge` says so (staging, and pages-site's only environment).
- CI previews every Deployment a pull request changes, through a reusable
  workflow `ci.yaml` calls on every pull request, so `ci-ok` stays the only
  gate ([ADR 12](0012-ci-ok-is-the-only-required-check.md)). The preview is
  commented on the pull request, with every secret value masked first,
  since no Actions masking reaches a comment. A fork's pull request that
  changes a Deployment fails.
- Merging deploys: the app's `deploy` task, then `smoke` if it has one. The
  deploy job's environment URL is the step output `url`, which
  `pulumi:deploy` sets from the stack's `url` output when the program
  exports one (the shop exports its web Worker's address).
- Success runs `promote <app> <environment> <version>` with the version just
  deployed. It opens the Deploy pull request for the next environment in
  the Chain, and does nothing at the end of the Chain, when `main` has moved
  on since the deploy, or when the next environment is already at or ahead
  of that version. Failure opens an issue naming the step, Deployment,
  version and run, and is fixed forward by a new pull request.
- Rollback is reverting a Deploy pull request. A production rollback
  reverts production's own Deploy pull request; `promote` won't move
  production back to match staging.
- A daily drift check runs each Deployment's `drift` task and opens an
  issue when the live state differs from the stack.
- Previews, deploys and drift checks of one Deployment share the
  concurrency group `deploy-<app>-<environment>`, queued, never cancelled,
  so they never fight over the Pulumi stack lock.

### Which commit runs what

- The bot and the workflows always run from the pinning commit: `main`, or
  the pull request's merge commit. Only the app's task runs from a worktree
  of the release tag (`deploy.py checkout`, then `run --checkout`), with
  `DEPLOY_DEPLOYMENT_DIR` pointing at the pinning commit's Deployment
  directory for the pin and stack config. So a fix to the deploy tooling
  reaches every app at once, and no environment ever runs `main`'s app code.
- A release older than the app's deploy tasks can't deploy: `run` fails
  with a plain message. Pin only releases that have the tasks.

### Credentials and identity

- The bot and workflows know only repository conventions. A job picks the
  GitHub environment, grants `id-token: write` and hands the environment's
  secrets to the app's task through the bot's `run`, as `DEPLOY_SECRETS`
  (`toJSON(secrets)`, less `github_token`). No step names a cloud, token or
  login. Jobs that run app tasks have only `contents: read` and
  `id-token: write` (and `pages: write` for Pages), and don't persist
  credentials.
- Each Deployment has two GitHub environments: `<app>-<environment>` for
  deploys, with the branch policy from `environments.toml`, and
  `<app>-<environment>-preview` for previews and drift checks, with no
  protection rules and `deployment: false`, so GitHub's Deployments view
  lists only real deploys. A Pages app has only `<app>-<environment>`: its
  preview runs in no environment. One local command,
  `mise run //deploy:setup -- <environment> <app>`, creates them
  idempotently and runs the app's own `setup` task.
- **Pulumi.** Stacks live in the Pulumi organisation `kerson` and are named
  after environments, qualified as `kerson/<environment>` so a local login
  with another default organisation can't reach a same-named stack. CI logs
  in through GitHub OIDC, asking for a personal token for user
  `CallumKerson` scoped to that organisation, with no stored Pulumi secret.
  The issuer's one allow rule matches this repository's immutable subject
  prefix, as `GET /repos/{owner}/{repo}/actions/oidc/customization/sub`
  reports it, plus `:environment:*`. Locally, the templates use the user's
  own login.
- **Cloudflare.** Each of the shop's GitHub environments holds one
  long-lived parent token, account-owned and scoped to that environment's
  two Workers: Workers editor for deploys, read-only for previews, each with
  `Account API Tokens Write`. The shop's tasks run Pulumi under `fnox exec`
  with a 30-minute child token leased from the parent, fail when the parent
  is missing, and revoke the lease afterwards whatever Pulumi's result. The
  setup CLI mints the parents with the Global API Key and pipes each
  straight into `gh secret set`; it never prints or writes one.
- The Cloudflare account ID (in `apps/shop/infra/fnox.toml`) and the
  account's `workers.dev` subdomain (in the shop's Pulumi program) are
  committed in plain text, by choice. Neither is a secret: the subdomain is
  in every Worker's URL, and the account ID grants nothing without a token.

### Per-Worker scoping is not a security boundary

The lab uses one Cloudflare account for every environment. A parent token
with `Account API Tokens Write` can list, roll, edit and delete every token
in the account and mint children beyond its own scope (tested 2026-12-08).
So scoping parents to one environment's Workers separates environments only
as far as the GitHub environments holding them do, as Pulumi's separation
rests on the issuer policy and the personal token. **Real production would
use one Cloudflare account per environment** (leases still work), **or
scoped tokens without `Account API Tokens Write`**. Don't copy the lab's
shortcut.

Likewise, `run` hands a job every secret it can see. The repository has no
repository or organisation secrets, so a job sees only its GitHub
environment's; any added later would reach every deploy task through
`DEPLOY_SECRETS`.

### The Pages exception

pages-site deploys through the same flow, as a single-environment app
(`production` only, auto-merged). GitHub Pages can only be deployed by the
`actions/deploy-pages` step, so the deploy workflow runs it for apps whose
kind is `pages`, from `pages-site-production`. This replaces ADR 24's
release-workflow exception with one in the deploy workflow, still keyed on
the `pages` task, not on an app. Its cost: GitHub lets a workflow on any
branch deploy Pages from a new environment with no protection rules, so the
`pages-site-production` branch policy guards only that environment, not
Pages itself.

## Consequences

- A release reaches staging with no manual step and production with one
  review and one merge, and every environment's state is a reviewed commit.
  The Deployments view and the history of `environments/` show what runs
  where.
- Adding a deployable app adds its tasks and directories under
  `environments/`, never workflow lines. Another platform, such as AWS or
  Google Cloud, adds tasks and a library, not changes to the bot.
- The shop's group gains a third language, so its CI job installs Python
  too.
- A pin bump selects only `custom:environments`, and an app change selects
  nothing there (scenarios 27, 28 and 29).
- There are no saved Pulumi plans, so a preview can be stale if a stack
  changes between preview and merge. A Deployment changes only through its
  own Deploy pull request or drift, and `open` force-updates the branch
  from `main` on every release, so this is accepted until it proves wrong.
- Environment separation in Cloudflare is by convention and GitHub
  environment, not by account; see above.
- Deploying needs the maintainer once, for the repository: the Pulumi OIDC
  issuer on `kerson`, and auto-merge allowed. Each new Deployment needs the
  maintainer to run `//deploy:setup` locally, and a Cloudflare app's needs
  the Global API Key for it, rotated afterwards.

## Links

- [#229](https://github.com/CallumKerson/monorepo-ci-lab/issues/229): the
  deployment spec; [#220](https://github.com/CallumKerson/monorepo-ci-lab/issues/220)
  the design map behind it
- [#243](https://github.com/CallumKerson/monorepo-ci-lab/pull/243): remove
  `infra/pulumi-py`
- [#244](https://github.com/CallumKerson/monorepo-ci-lab/pull/244): the
  shop as Worker bundles
- [#246](https://github.com/CallumKerson/monorepo-ci-lab/pull/246): the
  Worker library, the shop's `infra` and the `pulumi:*` templates
- [#247](https://github.com/CallumKerson/monorepo-ci-lab/pull/247):
  environments as data
- [#248](https://github.com/CallumKerson/monorepo-ci-lab/pull/248) and
  [#249](https://github.com/CallumKerson/monorepo-ci-lab/pull/249): the
  deploy bot and `setup`
- [#250](https://github.com/CallumKerson/monorepo-ci-lab/pull/250): the
  preview, deploy and drift workflows
- [#251](https://github.com/CallumKerson/monorepo-ci-lab/pull/251):
  pages-site on the flow
- [docs/REPORT.md: Deployments](../REPORT.md#deployments)
