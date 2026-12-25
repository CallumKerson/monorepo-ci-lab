# Contributing

## Checks

- `mise run '//...:test'` runs every project's type checks, lint and tests.
- `mise run test:affected` runs them only for the projects your branch
  changes since `main`, plus every project that depends on them.
- `mise run '//apps/shop:test'` runs a whole app group (see
  [App groups](#app-groups)).
- To run several tasks at once, separate them with `:::`:
  `mise run //apps/rs-cli:test ::: //libs/rs-core:test`. Without `:::`, mise
  passes the second name to the first task as an argument; nextest then
  treats it as a test filter and runs nothing.
- `mise run lint --base main` runs the file-local checks (formatters,
  spelling, Markdown and TOML lint) on the files you changed, as CI does;
  without `--base`, on every file. `mise run fmt` fixes what it can.

## Keep `--affected` correct

CI runs tier-2 checks only in the projects a change affects. mise learns which
projects exist and how they depend on each other from the workspace manifests:
`pyproject.toml` (uv), `package.json` (pnpm), `Cargo.toml` and `go.work`. When
a dependency is not in those manifests, mise cannot see it, and CI will skip a
project that your change can break.

### Dependencies mise sees on its own

- **Python**: a dependency on another workspace member with
  `[tool.uv.sources] name = { workspace = true }`.
- **TypeScript**: a `"workspace:*"` (or any) dependency on another workspace
  package in `package.json`.
- **Rust**: a `path` dependency, directly or through `workspace = true`.
- **Go**: a `require` line in `go.mod` for another module in `go.work`. Keep
  the matching `replace` too, which `go mod tidy` needs.

Nothing else is needed for these.

### Dependencies you must declare

- **Across languages, or through files**: when a project reads, packages or
  tests another project's files (as the shop client's tests do with the API's
  contract, `apps/shop/api/routes.json`), add an edge in the root
  `.config/mise.toml`:

  ```toml
  [monorepo.projects."node:@mono/shop-client"]
  depends_add = ["cargo:shop-api"]
  ```

  The project IDs come from `mise tasks graph`. A changed file in a project
  now selects every project that depends on it, and the dependent's
  `typecheck` task runs the upstream project's `typecheck` first (`^typecheck`),
  which also puts the upstream project's sources into the dependent's cache
  key. When the upstream project has no `typecheck` task, list the files the
  dependent reads in its `sources` too, as the shop client does with
  `../api/routes.json` in `apps/shop/client/.config/mise.toml`.

### Check your edge

1. Run `mise tasks graph` and find your project in the list, with the new
   dependency.
2. Change a file in the upstream project and run
   `mise run --affected --affected-uncommitted --affected-explain --dry-run test`.
   Your project should appear with `depends on affected project`.
3. Add a scenario to `scripts/scenarios.py` that breaks the upstream project in
   a way only your project's tests notice, and run
   `uv run scripts/scenarios.py --only <id> --runs 1 --caches warm`. The
   mutation must be reported as `caught`.

### New projects

- Put the project under `libs/` or `apps/`, with a
  `.config/mise.toml` whose tasks extend the shared templates in the root
  `.config/mise.toml` (for example `extends = "py:test"`). The config root
  globs pick it up; for a new top-level directory, add one to `config_roots`.
  Without it, mise still finds the project from its workspace manifest but
  loads none of its tasks, so the CI plan fails: every workspace project needs
  a `test` task. Its `include` paths resolve from the `.config/` directory
  (`../../../toolsets/python.toml`), but every other relative path, such as a
  `[deps]` provider's `dir` or a task's `sources`, resolves from the project
  directory.

- Share code through `libs/`. A project may not depend on an app in its
  workspace manifest, except a part of its own app group; hk's
  `project_boundaries` step fails the commit otherwise. Move the shared code
  into a library instead.

- A file that belongs to no project, at the repository root or in a new
  top-level directory, selects every project. That is deliberate for shared
  configuration. For files that no task reads, add a glob to
  `[monorepo].affected_ignore`, as `docs/**`, the root `README.md`, `LICENSE`
  and `.github/renovate.json` are. A file that some projects' tasks read but
  that is not a workspace manifest can be a task-less project of one file
  that those projects depend on, as `tsconfig.base.json` is
  (`custom:root-tsconfig`). A README inside a project belongs to that
  project: editing it starts CI jobs for the project and its dependents,
  which restore every result from the task cache.
  If a task reads the README (doctests, `include_str!`, package metadata),
  list it in that task's `sources`.

## Tools

- A language's tools go in its file in `toolsets/`, which the language's
  projects include. mise selects the projects whose config includes a changed
  file, so bumping a tool there selects only them (direct includes only: a
  toolset must not include another file).
- The root workspace manifests (`package.json`, `pnpm-workspace.yaml`,
  `pyproject.toml`, `go.work`, `Cargo.toml`) select only their language's
  projects, and the lockfiles (`pnpm-lock.yaml`, `uv.lock`, `Cargo.lock`)
  only the projects whose locked dependencies changed, and their dependents.
- Each Python project declares its own dev dependencies (pytest) in its
  `pyproject.toml`, not the root's. mise attributes `uv.lock` changes to
  workspace members only, so a package that only the root's dev group pulled
  in would select no project when it changed.
- Tools that only hk runs (linters, scanners and hk itself) go in
  `.config/mise/conf.d/lint.toml`, which is in `affected_ignore`. Bumping one
  selects no projects, and
  `mise run lint --base` then checks every file, not just the changed ones.
  CI's test jobs disable these tools, so they stay out of task cache keys.
- Only tools that both hk and project tasks run go in the root
  `.config/mise.toml` (just oxlint). Bumping one reruns everything.
- `.config/mise.lock` locks every project's tools. When a commit changes a
  mise config, hk's pre-commit hook runs `mise lock` and adds the refreshed
  lock to it; CI's lint job fails a stale lock, and its other jobs install
  with `MISE_LOCKED=1`. Renovate refreshes the lock in its own bumps.

## App groups

An app group is one app made of several projects, such as a backend, a UI and
a library only that app uses, in any mix of languages. `apps/shop` is one: a
Rust API (`api`), a TypeScript client library (`client`), a TypeScript UI
(`web`) and the Pulumi program that deploys them (`infra`, Python). Each
component is an ordinary project with its own
`.config/mise.toml`, tools and tasks, and can use the repository-wide
libraries in `libs/` like any other project. The group adds:

- **One CI job for the whole app.** `apps/shop/.config/mise.toml` has a
  `test` task that depends on every component's `test`. A change to any
  component, or to a library one of them uses, selects the group, and CI's
  planner runs the group's job instead of a job per component.
- **Settings the whole app shares.** Components inherit the group config's
  `[env]` and `[tools]`. Keep language toolchains in the components (through
  `toolsets/`), or every component's job installs them all.

### Adding one

1. Make `apps/<app>/` with a `.config/mise.toml` holding the group's `test`
   task (copy `apps/shop`'s), and one directory per component, each set up as
   in [New projects](#new-projects). Includes and `[deps]` provider `dir`s are
   one level deeper: `../../../../toolsets/rust.toml` and `dir = "../../.."`.
   List any variable the group's `[env]` sets in `task_config.global_env`
   (see [Inside a group](#inside-a-group)).

2. Add each component to its language's workspace: `members` in `Cargo.toml`
   or `pyproject.toml`, `packages` in `pnpm-workspace.yaml`, `use` in
   `go.work`. mise finds projects and their dependencies from these.

3. In the root `.config/mise.toml`, add the components' directory to
   `config_roots` as `"apps/<app>/[!.]*"`. With `*`, the group's own
   `.config` directory matches too and becomes a bogus project.

4. In the same file, declare the group as a project that depends on its
   components:

   ```toml
   [monorepo.projects."custom:<app>"]
   root = "apps/<app>"
   depends_add = ["cargo:<app>-api", "node:@mono/<app>-web"]
   ```

   Without this, the group's config belongs to no project, so a change to it
   selects every project in the repository, and a change to a component never
   selects the group's `test` task.

5. Give each Rust component a nextest profile named after its crate in
   `.config/nextest.toml`, as the existing ones are.

6. Check it: `mise run --affected --affected-uncommitted --affected-explain
   --dry-run test` after touching a component should list the component and
   `custom:<app>`. On the pull request, the `affected` action's job summary
   should list one test job for the group covering all its components.

### Inside a group

- Components depend on each other through their manifests, like any other
  projects. When one reads another's files instead, as `client`'s tests read
  `api/routes.json`, declare the edge (see above) **and** add the file to the
  reader's test `sources`. The edge selects the reader; `^typecheck` would
  carry the upstream files into its cache key only if the upstream project
  had a `typecheck` task, and a Rust project has none.
- Add every variable the group's `[env]` sets to `task_config.global_env` in
  the root `.config/mise.toml`. mise's cache key holds only the config file
  that defines a task, and `[env]` from any other config only through that
  list, so without it a component would restore results from before the
  variable changed. hk's `group_env` step fails when one is missing.

## Releases

Every top-level directory in `apps/` is an app, named after its directory,
and has its own release pull request, as with release-please's separate pull
requests. `.github/workflows/release.yaml` makes them with the release
actions of
[mise-monorepo-actions](https://github.com/CallumKerson/mise-monorepo-actions)
([ADR 41](adr/0041-release-with-the-release-actions.md)). Release an app by
merging its pull request, whenever suits it: the others wait.

- Each push to `main` opens or updates `chore(release): <app> v<version>` on
  branch `release/<app>` for every app with unreleased changes. It updates the
  app's `CHANGELOG.md`, in a section headed by the release's tag, and its
  version; the pull request's description is that section's body. Merge it
  with squash, and the next run tags the merge commit `<app>-v<version>` and
  drafts the release `<app> v<version>`, with the same body as its notes.

- A release stays a draft until `release-package.yaml` has built, attached and
  signed its files, and then publishes it. If a job fails, fix the cause and
  rerun the workflow: every run finishes the drafts it finds. An app gets no
  new release pull request until its draft is published.

- A new app opts in with these tasks. Without them it's never released.

  ```toml
  [tasks.next-version]
  extends = "release-next-version"

  [tasks.prepare-release]
  extends = "release-prepare"
  ```

- An app's version is its manifest's own version field: `version` in
  `pyproject.toml`'s `[project]` or `Cargo.toml`'s `[package]` (not
  `version.workspace`), or `package.json`'s `version`. The release pull
  request also updates the app's entry in `uv.lock` or `Cargo.lock`. An app
  with no manifest (Go modules, app groups) records it in `VERSION`.
  That file is an app group's version. Its `prepare-release` depends on a
  task that extends `release-components`, as `apps/shop` does, which writes
  the same version into every component's manifest (so each needs its own
  version field, as `apps/shop/api` has).
  Only a version a merged release pull request set is released, matched by
  its title, so a manifest's version before the first release isn't one.

- `feat`, `fix`, `perf` and `revert` commits release an app; other types
  don't. An app's release covers its own directory and every project it
  depends on in mise's project graph, so the edges in
  [Keep `--affected` correct](#keep---affected-correct) also decide releases:
  a fix in `libs/ts-core` updates the release pull request of every app that
  uses it.

- An app group is one app, released as a whole, and its components aren't
  released on their own. Nothing outside `apps/` is released.

- To attach build artefacts to an app's releases, give it a task that writes
  them to its `dist/` directory, which is gitignored. `release-package.yaml`
  runs it at the release's tag and uploads every file in `dist/`.
  - A CLI gets a `binary` task (`extends = "go:binary"` or `"rs:binary"`; see
    `apps/go-cli`). It cross-compiles on Linux for Linux x64 and macOS arm64,
    and the release workflow signs each release with
    [packslip](https://packslip.dev), so mise installs and verifies it:
    `mise use packslip:github.com/CallumKerson/monorepo-ci-lab/go-cli`.
    mise pins the workflow that signed a tool. go-cli 0.4.0, rs-cli 0.3.0,
    rs-tool 0.3.0 and earlier were signed by `release.yaml`, so to update a
    CLI installed from one of those, first run
    `mise packslip forget github.com/CallumKerson/monorepo-ci-lab/<app>`.
    Rust links with zig (cargo-zigbuild), which needs no Apple SDK for
    pure-Rust crates; a crate that links a C library may not cross-compile.
  - Anything else, such as a Python wheel, gets a `build` task
    (`extends = "py:build"`), built once on Linux.

- `apps/pages-site` is the repository's GitHub Pages site. Its `pages` task
  (`extends = "ts:pages"`) builds it into `dist/`. It deploys like any other
  app, to `production` only: publishing a `pages-site` release opens a
  Deploy pull request that auto-merges once its preview builds the site, and
  the deploy workflow then builds it at the release's tag and deploys it from
  the `pages-site-production` environment. Merge the site's release pull
  request to publish a change to it.

- The workflow acts as a GitHub App, so release pull requests start CI and
  can pass required checks, and its commits are signed.
  `actions/create-github-app-token` mints a token from the app's client ID and
  private key, which live in the `release` environment (the
  `RELEASE_APP_CLIENT_ID` variable and `RELEASE_APP_PRIVATE_KEY` secret). Only
  `main` may use that environment, and each job revokes its token when done.

- Releases go on the commit that recorded the version, not the latest on
  `main`. `main` has no merge queue; [Releasing through a merge
  queue](merge-queues.md) explains how to add one without a release pull
  request shipping changes its changelog doesn't list.

## Deployments

A release of a deployable app is deployed through Deploy pull requests, one
environment at a time
([ADR 25](adr/0025-deploy-released-apps-through-deploy-pull-requests.md)).
`deploy/deploy.py` (the deploy bot), `deploy/setup.py` and the workflows
`open-deploy.yaml`, `preview.yaml`, `deploy.yaml` and `deployment.yaml` in
`.github/workflows/` do the work; they know only the conventions below. Each
command's arguments are in its `//deploy:*` task's `usage`
(`mise run //deploy:<command> --help`).

- An app is deployable when it has `preview` and `deploy` tasks, or a
  `pages` task. `smoke`, `setup` and `drift` are optional. Each task reads
  the environment from `$DEPLOY_ENVIRONMENT` and brings its own credentials;
  a Pulumi app extends the `pulumi:*` templates, as `apps/shop/infra` does.
- Each Deployment is a directory, `environments/<environment>/<app>/`, with
  a `deployment.toml` pinning a released `version` and, for a Pulumi app,
  its stack config. Without a `version` it's unpinned: set up, with nothing
  deployed, and skipped by previews, deploys and drift checks. A pin's
  release must have the app's deploy tasks; `check` fails one that
  doesn't, fetching the release's tag from origin when the clone lacks it.
  `environments/environments.toml` lists the environments in order with
  their defaults. `mise run //environments:test` checks them all, and
  every deployable app needs at least one Deployment.
- A Deployment whose tasks need secrets has a secrets file, `fnox.toml`,
  that holds them age-encrypted: profile `deploy` for deploys and smoke
  checks, `preview` for previews and drift checks. Each GitHub environment
  holds one secret, `FNOX_AGE_KEY`, which decrypts its profile, and the
  workflows hand the task nothing else. An app without secrets, like
  pages-site, has no file and no key. Never add other secrets to a GitHub
  environment, and never decrypt a secrets file locally: only 1Password
  and the GitHub environments hold the keys.
- Don't edit pins by hand. Publishing a release opens the Deploy pull request
  for its first environment (`open-deploy.yaml`, which you can also run by
  hand with the release's tag); merging deploys, and a successful deploy opens
  the next environment's. To roll back, revert a Deploy pull request.
  Reverting a Deployment's first pin leaves it unpinned, so nothing
  deploys it or checks it for drift, but doesn't take down what's running
  there.
- To add a Deployment, first run
  `DEPLOY_OP_VAULT=<vault> mise run //deploy:setup -- <environment> <app>`
  locally; it doesn't need the Deployment's directory. It creates the GitHub
  environment `<app>-<environment>`, and `<app>-<environment>-preview` for
  an app with a `preview` task (a Pages app gets only the first; its preview
  runs in no environment). For an app with a `setup` task, it then gives
  each GitHub environment an `FNOX_AGE_KEY`, saving the private key in the
  1Password vault `DEPLOY_OP_VAULT` names and the public key in the secrets
  file, and runs the app's own `setup` task, which writes the app's secrets
  into that file. For the shop that needs the Cloudflare Global API Key (see
  `apps/shop/infra/.config/mise.toml`). Rerunning it is safe: it keeps a
  key when the file has a recipient and the GitHub environment has an
  `FNOX_AGE_KEY`, without checking that they match. Then commit the
  directory, secrets file included, unpinned: a `deployment.toml` with
  your settings, such as `auto_merge`, and no `version`. The next release
  of the app opens the Deploy pull request that pins it, for the first
  environment in its Chain, and Promotion pins the rest. To deploy the
  app's current release without waiting, a maintainer can run
  `mise run //deploy:open -- <app>-v<version>`, which opens the same
  Deploy pull request for the first environment. For a later environment,
  `promote` does it from the one before, where that version is pinned:
  `mise run //deploy:promote -- <app> <previous> <version>`. Both need
  `GH_TOKEN`, and a release with the app's deploy tasks.
- Merge a secrets file's pull request promptly after setup. Until it
  merges, jobs read `main`'s file: when setup made a new key, that key
  can't decrypt the file, so the environment's jobs fail. And the shop's
  setup keeps only the newest two parent tokens per GitHub environment, the
  new one and the one `main` holds, so a second run before the first's
  file merges deletes the token `main` still holds. The next run cleans up
  the older one.
- To rotate a token, rerun setup; after a suspected leak, rerun with
  `--new-keys`
  (`mise run //deploy:setup -- <environment> <app> --new-keys`), which also
  replaces a lost key. A leaked key decrypts everything ever encrypted to
  it from git history, so rotate the key, not just the token. Commit the
  secrets file it changes through a pull request.
- A job whose task needs secrets runs it under `fnox exec --redact`, which
  shows each secret value as `[REDACTED]` in the task's output, the preview
  comment included (a value under 3 characters isn't redacted). fnox
  redacts only output that isn't a terminal, so `run` always pipes the
  task's output through itself: a local run in a terminal is redacted too,
  though the task's output loses its colour. When the job fails with
  fnox's error that it can't decrypt a secret, the GitHub
  environment's `FNOX_AGE_KEY` doesn't match the secrets file's recipient:
  rerun setup with `--new-keys` and merge its file change.
- `mise run //deploy:run -- <app> <environment> preview` runs a task locally
  with your own logins. It runs this checkout's app code: to preview the
  pinned release, add a worktree of its tag with
  `mise run //deploy:checkout -- <app>-v<version> <directory>` and pass
  `--checkout <directory>` (an absolute path). Without `--secrets`, `run`
  doesn't read the secrets file, so the shop's tasks need that
  environment's parent `CLOUDFLARE_API_TOKEN` from your own secrets: run
  under `fnox exec` or `op run`. Its `fnox.toml` declares the token with
  `env = false`, and `FNOX_IF_MISSING=error` fails the task without it.
