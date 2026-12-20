# Glossary

The terms the docs, scripts and ADRs use, and the words to avoid for them.

## The repository

**Project**:
A directory mise treats as one unit, with its own `.config/mise.toml` or a
`custom:` declaration in the root config. It has an ID such as
`uv:py-cli` or `node:@mono/ts-core`, and every project from a workspace
manifest has a `test` task.
_Avoid_: package (except for a language's own packages), module, workspace

**Library**:
A project in `libs/`, shared by any number of other projects and never
released on its own.
_Avoid_: lib (in prose), shared app

**App**:
A top-level directory in `apps/`, released on its own. No project depends
on an app, except within its own app group.
_Avoid_: service, package, binary

**App group**:
An app made of several projects, its components, one level down in its
directory, possibly in different languages. Declared as a `custom:`
project that depends on its components, and tested in one CI job.
`apps/shop` is one.
_Avoid_: multi-module app, sub-app, workspace

**Component**:
A project inside an app group.

**Toolset**:
A language's tool versions, in `toolsets/<language>.toml`, which each of
that language's projects includes.
_Avoid_: toolchain (for the file)

**Lint-only tools**:
The tools only hk runs, in `.config/mise/conf.d/lint.toml`. Bumping one
selects no projects.

**Task template**:
A shared task in the root `.config/mise.toml` (`py:test`, `rs:lint`) that
projects extend.

**Shared tooling**:
Code that works across projects: the CI planner, the release and deploy
tooling, workflows, hk steps and task templates. It works by convention,
never by naming a project (ADR 24).
_Avoid_: infra code, platform code

## Selection

**Project graph**:
The projects and the edges between them, as mise builds it from the
workspace manifests and the root config (`mise tasks graph`).

**Edge**:
A dependency of one project on another in the project graph.
A **declared edge** is one added with `depends_add` because no manifest
shows it.

**Affected**:
Selected by `mise run --affected`: a project with a changed file, or one
that depends on such a project, transitively.
_Avoid_: changed (for dependents), impacted

**Selection**:
The set of projects a change makes affected, or the act of choosing it.

**Tier 1**:
The file-local checks hk's `ci` hook runs on the changed files
(`mise run lint`). Also called tier-1 lint.

**Tier 2**:
The project-level checks: each affected project's `test` task, with its
type checks and lint.

**Plan**:
The CI job that runs the pinned `affected` action to turn the affected
`test` tasks into the job matrix and provides the CodeQL and preview jobs
with the event's languages and changed files.

**Full run**:
A run that selects every project: pushes to `main`, the weekly refresh,
or a change to a file outside every project.

**`ci-ok`**:
The CI job that is the only required check. It fails unless every job
the plan needs succeeded.

**Scenario**:
A test of the pipeline in `scripts/scenarios.py`: a harmless change that
must select exactly the expected projects and pass, and a mutation that
must fail.

**Mutation**:
A scenario's breaking change, which only the selected projects' checks
can catch.

## Caches

**Task cache**:
mise's cache of task results, keyed on each task's sources, config, tools
and dependencies. Written only on `main`.
_Avoid_: build cache

**Build cache**:
A compiler's own state between runs: cargo's `target/`, Go's `GOCACHE`.

**Weekly refresh**:
The scheduled full run on `main` that keeps every current task cache
entry in use, so pruning doesn't remove it.

## Releases

**Release**:
A version of an app, published as a GitHub release tagged
`<app>-v<version>`, from a merged release pull request.
_Avoid_: tag, version (for the published thing)

**Release pull request**:
The pull request `chore(release): <app> v<version>`, on branch
`release/<app>`, that proposes an app's next version and changelog.
Merging it makes the release.

**Release version file**:
`.release-version`, which records the version of an app that has no
manifest version field: Go apps and app groups. An app group's components
take their version from it in each release pull request.

**Binary**:
A CLI app's cross-compiled executables, built by its `binary` task and
signed with packslip so mise can install them.

## Deployments

**Environment**:
A place an app runs, such as `staging` or `production`, listed in order in
`environments/environments.toml` with its defaults. Not a GitHub
environment: each Deployment has its own, `<app>-<environment>`.
_Avoid_: env, stage

**Deployment**:
An app in an environment: one `environments/<environment>/<app>/`
directory, whose `deployment.toml` pins the released version it runs.
_Avoid_: deploy (as a noun), instance

**Unpinned Deployment**:
A Deployment whose `deployment.toml` has no `version`: set up, with
nothing deployed yet, until its first Deploy pull request pins a release
that has the app's deploy tasks.
_Avoid_: empty Deployment, version 0

**Secrets file**:
A Deployment's optional `fnox.toml`, beside its `deployment.toml`, holding
the secrets its tasks need, age-encrypted, in two profiles: `deploy` for
the GitHub environment `<app>-<environment>` and `preview` for
`<app>-<environment>-preview`. An app that needs no secrets has none.
_Avoid_: environment secrets file (a GitHub environment has secrets of its
own), env file

**`FNOX_AGE_KEY`**:
The one secret in each of a Deployment's GitHub environments: the
post-quantum age identity that decrypts its profile of the Secrets file.
Its public key is that profile's recipient; the identity is kept in
1Password and the GitHub environment, nowhere else. `//deploy:setup`
makes it.
_Avoid_: deploy key, age key (alone)

**Deploy pull request**:
The pull request `chore(deploy): <app> v<version> to <environment>`, on
branch `deploy/<environment>/<app>`, that changes a Deployment's pin.
Merging it deploys that version.
_Avoid_: deploy PR (in prose)

**Chain**:
The environments an app deploys through, in `environments.toml`'s order:
those where it has a Deployment.

**Promotion**:
Opening the Deploy pull request for the next environment in an app's
Chain, with the version that just deployed and passed its smoke check.

**Preview**:
What a Deploy pull request would change, from the app's `preview` task, or
`pages`, for a Pages app, at the pinned release, commented on the pull
request. A failed preview fails `ci-ok`.

**Smoke check**:
The app's optional `smoke` task, run after a deploy. It must pass before
Promotion.

**Drift check**:
The daily run of an app's `drift` task, which fails, and opens an issue,
when a Deployment's live state differs from what was deployed. The next
drift check that passes closes the issue.

## Security

**Audit**:
A scan of dependencies, workflows or mise tools, run through hk's `audit`
hook and reported to code scanning. Findings never fail CI.
_Avoid_: lint (for audits)
