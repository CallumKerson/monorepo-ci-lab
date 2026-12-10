# Report: fast, correct PR CI for a polyglot monorepo

## Summary

- **Use `mise run --affected` for tier 2.** It selected exactly the expected
  projects in all 17 scenarios (or, for one lockfile change, a wider set
  that is still safe) and caught every breaking mutation. hk's
  `workspace_indicator` missed 6 of 11 mutations: every break that only a
  dependent project can see.
- **One CI job per affected project**, named after its directory
  (`apps/py-cli`), so a PR's checks list the projects it touches. Each job
  installs only its project's tools: they come from `toolsets/`, which each
  project includes, so CI keeps no tool lists.
- **Tier 1 runs `mise run lint`**: hk's `ci` hook on the changed files, with
  no language toolchain installed. A docs-only change takes about 0.9 s and
  selects no tier-2 work.
- **mise's artifact cache does the rest.** With the caches a main run leaves
  behind, a full run (any root config change) drops from about 16.5 s to
  6.2 s here, and an empty re-push costs 0.9 s.
- **On GitHub, a one-project PR takes 33 s end to end**, and a Rust change
  with a dependent 43 s; a full run on main, 17 jobs in parallel, 75 s.
  Selection was right every time, and stacked PRs check only their own
  layer. See [On GitHub](#on-github).
- **Fifteen fixes were needed to make it correct and fast**: five found by
  the local scenarios and ten only on GitHub, four of them cache bugs that
  failed silently. See [What had to change](#what-had-to-change).
- **mbx loses to rust-cache on hosted runners** (35 s against 27 s for a warm
  Rust job); it is for self-hosted runners with a persistent store.
- **A remote task cache works, but writes only from protected branches.**
  Locally it matched the local task cache to within 0.3 s on every scenario.
  See [Remote task cache](#remote-task-cache).
- **Each project's task cache is pruned by last use.** Its job on main
  drops entries no run has used in 14 days, and a weekly full run on main
  uses every current one. See [Pruning](#pruning).
- **Apps deploy through Deploy pull requests** that move a released version
  through each environment. A pin bump selects only the environments
  project, so a Deployment changes only on purpose. See
  [Deployments](#deployments).

The scenario and benchmark timings are local, on an Apple silicon Mac, with
each pipeline run in a fresh clone at a fixed path, like a CI runner. They
show relative cost; [On GitHub](#on-github) has the hosted-runner wall-clock
times.

## Tool versions

| Tool                        | Version                                |
| --------------------------- | -------------------------------------- |
| mise                        | 2026.12.3                              |
| hk / pkl                    | 2.13.0 / 0.33.1                        |
| Python / uv / ruff / ty     | 3.14.10 / 0.13.9 / 0.17.6 / 0.0.107    |
| pytest                      | 9                                      |
| Node / pnpm                 | 26.13.1 / 12.22.0                      |
| tsrs                        | 7.1.0-beta.tsrs5                       |
| TypeScript (native `tsc`)   | 7.0.2                                  |
| oxlint / oxlint-tsgolint    | 1.94.0 / 7.0.2008                      |
| oxfmt                       | 0.79.0                                 |
| vitest / vite / rolldown    | 4.1.12 / 8.3.8 / 1.2.19                |
| happy-dom                   | 20.14.6                                |
| Go / golangci-lint          | 1.27.4 / 2.15.0                        |
| Rust / cargo-nextest        | 1.100.0 / 0.9.152                      |
| mr-boxington (mbx)          | 1.30.0                                 |
| cargo-hakari                | 0.9.39                                 |
| typos / rumdl / tombi / ryl | 1.52.1 / 0.3.2 / 1.11.1 / 0.30.0       |
| jactionlint / shellcheck    | 2.6.0 / 0.11.0                         |

Actions, pinned by commit SHA: checkout 7.0.1, mise-action 5.3.0, cache 6.1.0,
upload-artifact 7.0.2, download-artifact 8.0.2, rust-cache 2.9.3. The mbx
comparison used mr-boxington-action 1.7.4, and cargo-hakari runs only in
`scripts/bench.py`.

## How the pipeline works

| Tier              | Runs                                                                                                        | Selected by                                                              |
| ----------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| 1. File-local     | hygiene checks, typos, rumdl, tombi, ryl, pkl, jactionlint, betterleaks, ruff, oxfmt, oxlint (syntax)        | `mise run lint --base <merge base>` (hk's `ci` hook, changed files only) |
| 2. Project-level  | ty + pytest; tsrs + type-aware oxlint + vitest; golangci-lint (with gofmt) + go test; rustfmt + clippy + nextest | `mise run --affected test`; each `test` depends on its project's checks  |
| 3. Within-project | Go's test cache; mise's per-task artifact cache                                                             | content hashes                                                           |

gofmt and rustfmt need their toolchains, so they run in each project's lint
task, not tier 1. Locally, hk's `pre-commit` and `fix` hooks still run them,
through each project's `fmt` task; `mise run fmt` fixes everything.

### Before a push

The `pre-commit` hook runs tier 1 and a secret scan of the staged lines,
so type errors and the project linters (ty, tsrs, type-aware oxlint,
golangci-lint, clippy) used to show up first in CI. hk's `pre-push` hook
runs them for the affected projects
(`.config/hk/scripts/affected-checks.sh`):

```sh
mise run --affected --affected-base "$(git merge-base origin/main HEAD)" \
  --affected-head HEAD typecheck ::: lint
```

It is tier 2 without the tests. A project skips a task it doesn't define
(Go and Rust have no `typecheck`, Python no `lint`), and a push that selects
no project with either task runs nothing. Each project's `[deps]` providers
run first, so a fresh clone installs its pnpm and uv packages on the first
push, and cargo fetches crates as usual. Measured on an M-series Mac with the
toolchains installed (2026-12-04):

| Push                                    | Result                               | Empty task cache | Repeat push |
| --------------------------------------- | ------------------------------------ | ---------------- | ----------- |
| Docs only                               | nothing selected                     | 0 s              | 1 s         |
| TS type error in ts-ui-kit              | caught (tsrs, TS2322)                | 3 s              | 1 s         |
| Python return type in py-common         | caught (ty)                          | 1 s              | 1 s         |
| Unchecked error in go-common            | caught (golangci-lint errcheck)      | 1 s              | 1 s         |
| `&Vec` argument in rs-core              | caught (clippy `ptr_arg`)            | 4 s              | 1 s         |
| Root `.config/mise.toml` comment        | all 28 tasks pass                    | 12 s (1)         | 2 s         |
| Fresh clone: py, TS and Rust changes    | installs packages, caught clippy (2) | 6 s              | 3 s (fixed) |

1. With no `target/`, `GOCACHE` or golangci-lint cache. With warm build
   caches, 5 s: clippy checks crates without building them.
2. A function added after rs-core's `tests` module (clippy's
   `items_after_test_module`), which the commit hook let through. The
   run stopped there, before rs-cli's and shop-api's lints, which depend on
   rs-core's. With the function moved, every task passed.

A machine without the toolchains also downloads them on the first push,
which takes minutes, mostly for Rust. The hook checks HEAD, so pushing a
branch other than the checked-out one checks the wrong commits, and a stale
`origin/main` selects more projects, never fewer.

The `pre-push` hook also scans every pushed commit for secrets with
betterleaks, so a secret that a later commit removes still can't leave the
machine ([ADR 28](adr/0028-scan-for-secrets-before-commit-push-and-in-ci.md)).

`.github/workflows/ci.yaml` has four jobs:

1. **plan** runs `mise run //scripts:plan`, which finds the merge base
   (`git merge-base origin/$BASE_REF HEAD` for a PR, none on main, schedule
   and dispatch, which means a full run), logs why each project is affected,
   and asks mise for the affected `test` tasks, each with every task it runs
   and the projects that own them (`--affected-json`), and returns one matrix
   entry per project: its directory, its task, the ecosystems of those
   projects and its `--task-cache` mode (`task-cache`). A full run asks
   the same question between two throwaway commits, one empty and one with
   the whole tree, so every file counts as changed. The script keeps no
   project or tool list.
2. **lint** runs tier 1. It installs only the root's tools, all of them lazy,
   so hk and each linter install the first time they run.
3. **test** runs one job per affected project, named after the project's
   directory. `mise run` installs the tools of every project whose tasks it
   runs: an app group's job gets every component's toolchain, because its
   test runs its components' tests. A local action, `restore-caches`,
   restores the caches for the ecosystems in the task's closure;
   `save-caches` saves them on main.
4. **ci-ok** always runs and fails if any needed job failed or was cancelled.
   It is the only required check, so skipped jobs never block a merge.

Pushes to main run everything and are the only runs that save caches. Pull
requests restore caches and use the mise task cache read-only.

### Test reports

Every test task writes a report to `reports/` in its project: JUnit XML from
pytest, vitest and nextest, and Go test JSON from gotestsum. The lint task
writes hk's step results the same way. After the task, even when it fails,
the lint and test jobs run [test-reports-action], which adds each report to
the job summary and sets a commit status per report, such as
`Tests (libs/py-common) / pytest`.

Each report is its test task's `outputs`, so a cache hit restores the report
along with the result, and an unchanged project still reports its tests.
nextest writes JUnit under `target/nextest/` by default, which mise's task
cache can't restore (outputs must be inside the project), so each crate has a
profile of its own (`.config/nextest.toml`) that writes the report straight
into the crate's `reports/`.

[test-reports-action]: https://github.com/CallumKerson/test-reports-action

## Correctness

Each scenario runs as a mutation (`scripts/scenarios.py`): a harmless change
must pass and select exactly the expected projects, and a breaking change must
fail. Raw results are in `docs/results/`. The `workspace_indicator` columns
here and under [Timings](#timings) come from the comparison that settled
selection; that variant has since been removed.

| #   | Change                                   | Expected selection                       | `--affected` selection | `--affected` mutation | `workspace_indicator` mutation |
| --- | ---------------------------------------- | ---------------------------------------- | ---------------------- | --------------------- | ------------------------------ |
| 1   | py-agent file                            | py-agent                                 | exact                  | caught                | caught                         |
| 2   | py-common signature (breaks py-cli)      | py-common, py-cli, py-lambda (1)         | exact                  | caught                | **not caught**                 |
| 3   | ts-core export (breaks web-ui, ts-cli)   | all TS projects, shop (1)                | exact                  | caught                | **not caught**                 |
| 4   | ts-ui-kit prop (breaks web-ui)           | ts-ui-kit, its 3 web apps, shop          | exact                  | caught                | **not caught**                 |
| 5   | ts-lambda handler                        | ts-lambda (1)                            | exact                  | n/a (removed in #230) | n/a (removed in #230)          |
| 6   | go-common signature (breaks go-cli)      | go-common, go-cli                        | exact                  | caught                | **not caught**                 |
| 7   | rs-core signature (breaks rs-cli)        | rs-core, rs-cli                          | exact                  | caught                | **not caught**                 |
| 8   | rs-tool failing test                     | rs-tool                                  | exact                  | caught                | caught                         |
| 9   | docs spelling                            | none (tier 1 only)                       | exact                  | caught                | caught                         |
| 10  | root `.config/mise.toml`                 | everything                               | exact                  | n/a                   | n/a                            |
| 11  | ts-cli dependency bump (with the lock)   | ts-cli; all TS acceptable                | acceptable (2)         | n/a                   | n/a                            |
| 12a | `Cargo.lock` (itoa)                      | rs-cli, rs-tool, shop                    | exact                  | n/a                   | n/a                            |
| 12b | `uv.lock` (jmespath)                     | py-lambda (1)                            | exact                  | n/a                   | n/a                            |
| 12c | `uv.lock` (pygments, through pytest)     | every Python project                     | exact (4)              | n/a                   | n/a                            |
| 13  | `apps/rs-tool/Cargo.toml`                | rs-tool                                  | exact                  | caught (3)            | caught                         |
| 14  | py-agent and go-service                  | py-agent, go-service                     | exact                  | caught                | caught                         |
| 15  | empty commit (no-op re-push)             | none                                     | exact                  | n/a                   | n/a                            |

1. When these were measured, the selection also held pulumi-py, a Pulumi
   program that packaged both Lambda apps through declared edges, and
   scenario 5's breaking mutation broke it. It was removed in #230, so
   scenario 5 now checks only the harmless change. The mutation counts in
   the summary and under [Comparisons](#comparisons) are as measured, so
   they include scenario 5's: `--affected` caught it and
   `workspace_indicator` did not.
2. mise narrows `pnpm-lock.yaml` changes by importer, but this change moved
   an entry in the shared `packages:` section that every TS project resolves
   through, so mise selected every TS project. That is the safe answer.
3. An unparsable `Cargo.toml` stops mise from building the graph. The plan job
   fails, and so does `ci-ok`: the pipeline fails closed.
4. pytest is in the virtual root's dev group, which no workspace member
   depends on. Since mise 2026.12.2 (jdx/mise#16405), a lockfile change mise
   cannot attribute to a member selects every Python project; before, it
   selected none.

## Timings

Median of 3 runs, in seconds, of tier 1 plus tier 2 for the harmless change.
"Warm" restores what a run on main leaves (mise task cache, `GOCACHE`, cargo's
`target/`) read-only; "cold" has none of those. Package stores (uv, pnpm,
cargo registry) are warm in both, as `actions/cache` restores them.

| #   | Change | `--affected` warm | `--affected` cold | `workspace_indicator` warm (5) |
| --- | --- | --- | --- | --- |
| 1 | py-agent | 1.80 | 1.78 | 1.37 |
| 2 | py-common | 3.35 | 3.46 | 1.36 |
| 3 | ts-core | 4.76 | 4.91 | 2.09 |
| 4 | ts-ui-kit | 3.04 | 3.16 | 2.31 |
| 5 | ts-lambda | 3.72 | 3.80 | 2.04 |
| 6 | go-common | 2.41 | 5.05 | 1.82 |
| 7 | rs-core | 2.59 | 7.13 | 1.77 |
| 8 | rs-tool | 2.13 | 5.41 | 1.65 |
| 9 | docs | 0.90 | 0.89 | 0.93 |
| 10 | root `.config/mise.toml` | 6.21 | 16.52 | 0.95 (4) |
| 11 | `pnpm-lock.yaml` | 2.90 | 4.93 | 0.89 (4) |
| 12a | `Cargo.lock` | 3.44 | 16.28 | 0.88 (4) |
| 12b | `uv.lock` | 3.44 | 16.67 | 0.90 (4) |
| 13 | rs-tool `Cargo.toml` | 2.20 | 5.40 | 0.94 |
| 14 | py-agent and go-service | 2.50 | 7.35 | 2.11 |
| 15 | empty commit | 0.85 | 0.86 | 0.88 |

4. Fast because it is wrong: no project owns the changed file, so hk runs
   nothing, and a toolchain bump or lockfile change goes unchecked.
5. From the first measurement, before the variant was removed; the other
   columns are from the rerun on 2026-11-24.

Every run is 0.3–0.7 s slower than in the first measurement. About 0.3 s of
that is tier 1 starting through `mise run lint` instead of hk directly (the
docs and empty-commit scenarios show it alone); the rest is the projects
having grown, and the TS providers now taking turns for the install.

What the numbers say:

- Python and TypeScript cost about the same warm and cold: their checks are
  fast, so most of the time is the install step (`uv sync`, `pnpm install`)
  and process start-up.
- Go and Rust are where caches pay: cold Rust runs take 5.4–7.1 s against
  2.1–2.6 s warm, and the full runs (10, 12a, 12b) drop from about 16.5 s to
  3.4–6.2 s.
- The mise task cache turns unchanged dependents into hits: in scenario 12a,
  every Python, TS and Go task restored its result and only Rust ran.

## On GitHub

The repository was pushed to a private GitHub repository on 2026-11-23 and
grown through eight feature PRs, two per language, each merged after CI passed.
Times are from the PR's check runs, on `ubuntu-latest`, after the cache fixes
below.

| PR  | Change                                            | Selected                                  | Task cache                                | Tier-2 jobs | Tier 2 | PR total |
| --- | ------------------------------------------------- | ----------------------------------------- | ----------------------------------------- | ----------- | ------ | -------- |
| #1  | py-common money and ledger, py-cli report         | py-common, py-cli, py-lambda, pulumi-py   | ts-core, ts-lambda type checks hit        | 1           | 30 s   | 53 s     |
| #2  | ts-core cart pricing, ts-ui-kit CartTable         | all TS, pulumi-py                         | py-common, py-lambda type checks hit      | 1           | 32 s   | 51 s     |
| #4  | go-common inventory, go-cli report, go-service API | all three Go projects                    | all changed, all ran                      | 1           | 18 s   | 34 s     |
| #6  | rs-core statistics and CSV reader, rs-cli `--csv` | rs-core, rs-cli                           | all changed, all ran                      | 1           | 22 s   | 45 s     |
| #7  | rs-tool log analyser with `regex` (`Cargo.lock`)  | everything                                | all 33 non-Rust tasks hit                 | 5           | 37 s   | 59 s     |
| #8  | ts-lambda zod API, web-ui cart page (`pnpm-lock.yaml`) | all TS, pulumi-py                    | TS tasks missed: the lockfile is an input | 1           | 37 s   | 54 s     |
| #9  | py-agent scheduler, py-lambda ledger import       | py-agent, py-lambda, pulumi-py            | py-common, ts-core, ts-lambda hit         | 1           | 29 s   | 52 s     |
| #10 | go-service order pipeline                         | go-service                                | changed, ran                              | 1           | 15 s   | 36 s     |

"Tier 2" is the slowest tier-2 job; "PR total" runs from the plan job's start
to `ci-ok`'s end. A full run on main took about 60 s with five parallel jobs.
These PRs ran the earlier design, one tier-2 job per ecosystem group.
pulumi-py, in four of the selections, was a Pulumi program that packaged
the Lambda apps; it was removed in #230.

### One job per project

The pipeline then moved to one job per affected project, so a PR's checks
read as the projects it touches rather than as ecosystem groups. Measured
with two throwaway PRs after main had saved its caches:

| Change                        | Jobs                   | plan | lint | Slowest project job | PR total |
| ----------------------------- | ---------------------- | ---- | ---- | ------------------- | -------- |
| py-agent file                 | apps/py-agent          | 11 s | 9 s  | 13 s                | 33 s     |
| rs-core file (rs-cli depends) | libs/rs-core, apps/rs-cli | 11 s | 10 s | 24 s, then 21 s (1) | 43 s  |
| main, full run                | all 17 projects        |      |      |                     | 75 s     |

1. 24 s with the Rust toolchain installed in every job; 21 s (rs-cli 16 s)
   once it was cached with the minimal profile. See fix 13.

The comparable PRs in the earlier design took 34–45 s for one ecosystem, so
the extra parallelism costs nothing at this size and gets cheaper as checks
grow. The Rust checks themselves took about 1 s on a warm `target/`; the
rest is start-up, checkout and restoring caches.

Each job checks only its own project's closure, so a dependency shared by
several selected projects (rs-core above) runs its checks in each of their
jobs. Those are task cache hits on a PR that does not change it, and a few
seconds when it does.

### Stacked PRs

Each PR in a stack compares against the branch below it, since `plan` takes
the merge base with the PR's base branch, so it checks only its own layer.
Caches saved on main restore on any branch.

Listening for `edited`, so a PR reruns when the layer below merges and GitHub
retargets it, was tried (#26) and reverted (#31), for two reasons:

- Skipped jobs still post check runs. A title edit, with every job skipped,
  posted `ci-ok` as skipped next to the real result, and GitHub counts a
  skipped required check as passing, so an edit could turn a failing PR
  green.
- The retarget does not happen here. Without automatic deletion of merged
  branches, GitHub closes a PR whose base branch is deleted rather than
  retargeting it.

Merge a stack with `gh stack merge`, which merges every layer at once, or
move it on with `gh stack sync`, which rebases and pushes the remaining
layers; a push reruns CI.

### Where the time goes

- **plan** takes 10–17 s: checkout with full history, mise-action, then mise
  building the project graph and the dry runs.
- **lint** takes about 10 s, and runs alongside the project jobs.
- **project jobs** spend most of their time on start-up, checkout and
  restoring caches. The checks themselves take a few seconds at this size:
  about 1 s of Go tests, 0.5 s of Rust compiles on a warm `target/`.

Lockfile PRs are the expensive ones. `Cargo.lock` selects every project, but
the per-ecosystem task cache turned that into a Rust-only run plus cache
hits. `pnpm-lock.yaml` is in every TS task's inputs, so a lockfile change
reruns every TS task even when, as in #8, it adds a package to one project.

## Comparisons

Raw numbers: `docs/results/bench.json`, from `scripts/bench.py`.

- **Project selection: `--affected` over `workspace_indicator`.** The latter
  missed 6 of 11 mutations (table above), so its variant was removed.

- **Rust cache: keep rust-cache on hosted runners.** Measured on GitHub with
  the task cache off, so every Rust check compiled (three runs each, medians,
  in seconds; raw data in `docs/results/gh-rust-cache.json`):

  | Cache      | State | Restore | Checks | Save | Rust job |
  | ---------- | ----- | ------- | ------ | ---- | -------- |
  | rust-cache | cold  | 0       | 23     | 0    | 46       |
  | rust-cache | warm  | 2       | 3      | 0    | 27       |
  | mbx        | cold  | 1       | 18     | 3    | 43       |
  | mbx        | warm  | 3       | 6      | 5    | 35       |

  Warm, rust-cache was faster on every part: checks took 3 s against 6 s,
  and mbx also saved after every manual run, because the benchmark allowed
  it. With the `github` backend, mbx transports the `target/` tree much as
  rust-cache does, so its local advantage (0.23 s against 2.75 s from an empty
  `target/`, from a store on disk) does not carry over. mbx belongs on
  self-hosted runners with a persistent `local` store or a `remote` one,
  where nothing is transported per job.

- **cargo-hakari: adopt when the Rust workspace grows.** Building rs-tool and
  then rs-cli one at a time, as the per-crate tasks do, compiled `serde_core`
  twice with different features; with hakari, once. At this size the wall time
  is the same (4.4 s). Adopting it means a `workspace-hack` crate and
  `cargo hakari generate --diff` in CI to keep it current.

- **Job topology: one job per project.** Grouping by ecosystem, with a
  single job for small PRs, was no faster at this size (34–45 s against
  33–43 s; see [One job per project](#one-job-per-project)), and a list of
  ecosystem groups says less about a PR than a list of projects. Per-project
  jobs get relatively cheaper as checks grow, since their start-up runs in
  parallel.

- **TS type checker: keep tsrs.** It took 1.01 s against 1.09 s for
  TypeScript 7's `tsc` across the five projects, and both checked every
  project correctly. tsrs installed from npm without trouble. `TS_CHECKER=tsc`
  switches back.

- **Vitest narrowing: keep whole projects.** Both modes caught both runtime
  breaks that only a dependent's test sees, and `--changed` was no faster
  (2.52 s against 2.45 s across the five projects). `--affected` already
  narrows, and `--changed` follows only imports, so it would miss fixtures and
  config files.

- **Rust test selection: try nextest `rdeps()` inside the Rust job.**
  `-E 'rdeps(=rs-core)'` selected the same crates (rs-core, rs-cli) in 0.27 s
  against 0.55 s, because it is one cargo invocation instead of one per crate.
  The filterset could be built from mise's affected Cargo projects.

## What had to change

These came out of the scenarios, not the docs:

1. **Installs are `[deps]` providers, not task dependencies.** A dependency
   with no `sources` has no cache key, and every task that depends on one
   misses the artifact cache (`cache miss: dependency completed without a
   cache key`). Each project declares a `[deps.uv]` or `[deps.pnpm]` provider
   instead. Providers run before the project's tasks, only when that project
   runs, and stay out of cache keys.
2. **The pnpm providers run one at a time.** Five TS projects each run
   `pnpm install` on the same workspace, and run together they failed about
   one cold run in six (`Failed to write shim file`). Chaining them with
   `depends` was not enough: a chain breaks when a link is not in the run, as
   in a closure that held ts-core and ts-lambda but not ts-ui-kit, which the
   rerun found. `scripts/pnpm-install.sh` now takes a lock around the
   install. The lock was first a directory made with `mkdir`, which failed
   about one TypeScript job in four on GitHub: Ubuntu 26.04's `mkdir`
   (uutils coreutils 0.10) let two processes create the same directory 255
   times in 300 races ([uutils/coreutils#16344](https://github.com/uutils/coreutils/issues/16344)). It is now a file the shell creates with `noclobber`
   (`O_EXCL`), 0 in 300. uv locks its environment, so the uv providers can
   run in parallel.
3. **`golangci-lint run --allow-parallel-runners`.** mise runs the Go lint
   tasks in parallel, and golangci-lint otherwise exits with `parallel
   golangci-lint is running`.
4. **No `name` in the root `package.json`.** With one, mise makes the
   repository root a Node project, which then owns every root file, so root
   config changes no longer select everything.

Six more came out of running on GitHub:

5. **oxfmt from aqua, not npm.** The default `oxfmt` backend is the npm
   package, which needs Node, so tier 1 failed to install it on a runner with
   no Node. The aqua binary needs nothing.
6. **Strip colour codes before parsing mise's dry run.** CI forces colour
   (`CLICOLOR_FORCE`), which wraps each `[task]` prefix in escape codes, so
   the planner saw no cross-language dependencies and the Python job lacked
   Node for ts-lambda's type check.
7. **One task cache for the whole repository.** Main saved one task cache
   per ecosystem job, but a small PR ran a single job named `all`, which
   looked for an `all` cache that never existed. Each main job then uploaded
   its task cache as an artifact, and `ci-ok` merged them into one entry that
   every job restored. Since #279 each project has a task cache of its own.
8. **Keep the task cache inside the workspace.** `actions/cache` rejects
   paths containing `..` and only logs a warning, so the cache at
   `$GITHUB_WORKSPACE/../mise-task-cache` was never saved and every PR
   missed. It is now `.cache/mise-tasks`, which is gitignored.
9. **Compile Rust on main even when the task cache could skip it.** Main's
   Rust checks were restored from the task cache, so cargo compiled nothing
   and rust-cache saved a `target/` with no build output (2.4 MB against
   42 MB). Its key then existed, so later runs never replaced it, and PRs
   touching Rust would compile cold. Main's Rust job now runs with the task
   cache `write-only`. The task cache records results, not build state: it
   restores nothing on a miss, which is exactly when a build cache is needed.
10. **Quote `on` and `off` in workflow inputs.** GitHub reads workflow files
    as YAML 1.1, so unquoted `on`/`off` became booleans and a dispatch with
    `task_cache=off` failed with HTTP 422. Neither jactionlint nor ryl flagged
    it.
11. **Keep mise-action's install step, limited with `monorepo: false`.**
    With `install: false`, so that `mise run` installs each project's tools,
    main never saved a tool cache: mise-action saves only after its own
    install step. Every job reinstalled its tools, 2 s in a Python job and
    9 s in a Rust one. With `monorepo: false` the step runs but covers only
    the root, whose tools are all lazy, and `cache_save_post` saves what
    `mise run` installed. A full run on main dropped from 107 s to 75 s.
    Leaving `monorepo` on is no better: mise-action then adds `--monorepo`
    and installs every project's tools in every job.
12. **Keep measurement output inside a project.** A file outside every
    project selects every project, so writing results to a root `results/`
    directory made a re-measurement run all 17 projects. They now go to
    `docs/results/`, which `affected_ignore` covers.
13. **Cache the Rust toolchain, with the minimal profile.** rustup keeps
    toolchains in `~/.rustup`, outside mise's data directory, so mise-action's
    tool cache never held one and each Rust job spent about 9 s installing
    it. `MISE_RUSTUP_HOME` moves it inside. That alone made Rust jobs slower
    (24 s to 28 s): the default profile includes `rust-docs`, about 900 MB of
    offline HTML, and restoring the 325 MB cache took 11 s. With
    `profile = "minimal"` and clippy and rustfmt listed, a restore takes 6 s
    and Rust jobs 16–21 s. The only thing dropped is `rustup doc`.
14. **Upload only the task cache entries a job wrote.** Each main job
    restored the whole merged task cache and uploaded the whole directory, so
    all 17 artifacts were identical copies (63 KB each). Uploading only the
    newer entries cut that to 0.6–3 KB per project, until #279 dropped the
    artifacts for a task cache per project.

And one locally, from the rerun of the scenarios:

15. **Pass the project's Python to the uv providers.** `[deps]` providers run
    with the tools of their `dir`, the repository root, which has no Python.
    On a machine with a global Python, uv built the shared venv with it
    (3.15 instead of the pinned 3.14). Runners have none, so CI was
    unaffected. Each provider now runs
    `uv sync --python "$(mise -C '{{ config_root }}' which python)"`.

Three more details of mise worth knowing:

- `task_config.global_inputs` makes tasks with no `sources` skip locally.
  mise gives such a task the global inputs as its sources, with automatic
  outputs, so `mise run lint` ran once and then printed "sources up-to-date,
  skipping" until the root config changed, passing files it never checked.
  CI never saw it: each runner starts with fresh mise state. `sources = []`
  does not help; `outputs = []` does, task by task. The root config is now
  in each language's input group instead, which the cached templates already
  list, so new tasks without sources are safe by default.
- `mise run a b` passes `b` to `a` as an argument. Separate tasks with `:::`.
  A task without a `usage` spec appends it to its command, and nothing warns:
  `mise run //apps/rs-cli:test //libs/rs-core:test` gave nextest a test
  filter that matched nothing (issue #43). Only `--no-tests=fail` made it an
  error rather than a pass.
- A file outside every project selects every project. Files no tier-2 task
  reads (`docs/**`, the root `README.md` and `LICENSE`, Renovate's config,
  the lint tools and hk-only linter configs) are in
  `[monorepo].affected_ignore`, so a change to them selects nothing. Before
  mise 2026.12.1 each needed a task-less project of its own. A change to
  `.github/` or the root config still runs everything, which is the safe
  answer.
- Projects see the root's input groups only with
  `[task_config] cascade = true`.

## Declared edges

| Edge                             | Declared in the root `.config/mise.toml`          | Why mise cannot infer it                                |
| -------------------------------- | ------------------------------------------------- | ------------------------------------------------------- |
| shop → its components            | `[monorepo.projects."custom:shop"]` `depends_add` | the group is a directory, not a package                 |
| shop-client → shop-api           | `[monorepo.projects."node:@mono/shop-client"]` `depends_add` | the client's tests read the API's `routes.json` |
| ts-core → `tsconfig.base.json`   | `[monorepo.projects."node:@mono/ts-core"]` `depends_add` | not a workspace manifest; every TS project extends it |

Since mise 2026.12.1, Go edges come from `require` lines in `go.mod`, so
go-cli → go-common needs no declaration.

`docs/CONTRIBUTING.md` explains how to declare one and prove it with a
scenario.

## Caching

| Cache                                     | Key                                         | Saved by       |
| ----------------------------------------- | ------------------------------------------- | -------------- |
| mise tools                                | mise-action, per closure ecosystems (`cargo/`, `node-uv/`); `lint/` and `custom/` shared, see below | main |
| mise task cache                           | `mise-tasks-<project-key>/` + SHA and run, prefix restore; pruned by the project's job | main, weekly refresh |
| uv cache                                  | `uv/` + `uv.lock` hash; the first job to save wins | main    |
| pnpm store                                | `pnpm/` + `pnpm-lock.yaml` hash; the first job to save wins | main |
| Go build and test cache, modules, golangci-lint | `go-<project>/` + `go.sum` hashes + SHA, prefix restore | main |
| Rust                                      | rust-cache, keyed per project (`v3-rust-<project>/`, `save-if`) | main |

`.github/actions/restore-caches` and `save-caches` hold the cache steps, so
the workflow passes only a project and its ecosystems.

Two tool caches are shared by jobs that install the same tools. Audit's job
saves `mise-v6-lint/` after installing every linter as well as their own
tools, and CI's lint job only restores it. The test jobs of `custom:`
projects (`scripts`, `release`, `deploy`, `environments`) save
`mise-v6-custom/`, which holds Python, uv and those projects' tools (git-cliff,
fnox, age, gh); CI's plan job and the release and deploy workflows only
restore it. mise-action saves only when its exact key missed, so if the plan
job, which installs only Python and uv, saved first, the test jobs' fuller set
would never be saved.

The task cache keys each task on its source contents, the config that defines
it, tool versions, the operating system, and the keys of the tasks it depends
on. Upstream sources reach a dependent's key through `^typecheck` (Python, TS)
and `^lint` (Go, Rust), so a cached pass cannot survive a change in a
dependency.

### Pruning

mise sets an entry's modification time when it stores the entry and again on
every hit, read-only included, and treats it as the entry's last use. Jobs on
main restore their project's newest task cache, and `actions/cache` keeps
modification times through the round trip. After its task, each job on main
runs `mise cache prune` with `MISE_TASK_CACHE_MAX_AGE=14d`, which removes
each entry unused for 14 days whole, then saves the project's cache as
`mise-tasks-<project-key>/<sha>-<run>-<attempt>`, where the key is the
project's path with `:` for `/`, so no project's prefix starts a nested
one's. Until #279 every job uploaded
its new entries and `ci-ok` merged them into one cache for the repository. Before mise 2026.12.1, prune judged each file by its
access time and could leave a manifest without its archive, so a script did
this.

Main runs only affected projects, so an unchanged project's entries would
age out even though its dependents' PRs still use them. The weekly refresh (a
scheduled full run on main, or `workflow_dispatch` with `refresh`) uses every
current entry. What survives is what the current tree needs, plus anything
used in the last 14 days.

### Cache budget

GitHub gives a repository 10 GB of Actions caches and, beyond it, evicts the
least recently used entries. On 2026-12-10 this repository held 10.9 GB in 110
entries, 9.9 GB of it mise tool caches: every tool bump on main wrote a new
entry under each prefix and left the old ones, the lint and audit jobs cached
the same linters four times, and Go keys included the commit, so every push
added an entry per Go project.

**The rule: each key prefix keeps one live entry.** A key's prefix is
everything up to its last `/` (`mise-v6-cargo/`, `go-apps/go-cli/`,
`v3-rust-apps/rs-cli/`); ending the name with `/` keeps `mise-v6-cargo/` apart
from `mise-v6-cargo-custom-node-uv/`. On main, the `prune-caches` jobs in CI
and Audit run after every job that saves, and
`.github/scripts/prune_caches.py` deletes all but the newest of main's
entries under each prefix. Keys without a `/` are left alone. Pull requests don't save, so their caches
never count. [ADR 34](adr/0034-keep-one-cache-entry-per-key-prefix-on-main.md)
records the rules a new cache has to follow.

Two guards keep pruning from taking an entry something still uses:

- **A superseded entry used in the last day stays.** A pull request based on
  an older main restores the entry for its own config or `go.sum`, which a
  newer save on main supersedes; the prune after the next push to main
  deletes it once nothing has used it for a day. The cost that remains: an
  open pull request not rebased after a tool, `go.sum` or rustc bump goes
  cold once its old entry has gone unused for a day, and compiles or installs
  from scratch until it is rebased.
- **A stale re-run deletes nothing.** The script exits without deleting when
  `GITHUB_SHA` isn't main's current head. A re-run of an older run on main
  can save entries newer than the current ones, with older contents, and
  pruning after it would delete the current ones.

What each kind holds, one entry per prefix (sizes from 2026-12-10):

| Cache | Prefixes | Each | Total |
| --- | --- | --- | --- |
| mise tools, test jobs | one per ecosystem mix (`cargo/`, `go/`, `node/`, `uv/`, `cargo-custom-node-uv/`) | 135–510 MB | 1.2 GB |
| mise tools, shared | `lint/`, `custom/` | 145–260 MB | 0.4 GB |
| mise tools, CodeQL | `codeql-go/` | 130 MB | 0.1 GB |
| Rust (`target/`, registry) | one per Rust project | 35–160 MB | 0.3 GB |
| Go (build, test and module caches) | one per Go project | 30 MB | 0.1 GB |
| pnpm store, uv cache | `pnpm/`, `uv/` | 20–90 MB | 0.1 GB |
| Task cache, audit reports | one per project (`mise-tasks-apps:py-cli/`), `mise-audit/` | under 1 MB | 0 |

That is about 2.2 GB. The app group's job is the largest tool cache, as it
installs every toolchain; a new ecosystem mix adds one tool cache, and a new
Rust or Go project one build cache.

Check usage with:

```sh
gh api repos/CallumKerson/monorepo-ci-lab/actions/cache/usage
gh cache list --ref refs/heads/main --limit 200 --sort size_in_bytes --json key,sizeInBytes
python3 .github/scripts/prune_caches.py --repo CallumKerson/monorepo-ci-lab --dry-run
```

The dry run lists what the next prune would delete. Outside Actions,
`GITHUB_SHA` is unset, so the head check is skipped. After a run on main it
should list nothing, until an entry it kept goes a day unused.

## Remote task cache

Tried locally only, on 2026-11-24, against `mbx-cache` (built from
`jdx/mr-boxington-cache` at `b59afa4`; the crates.io entry is an empty 0.0.0
placeholder) on loopback, with filesystem storage and a token grant.

`scripts/scenarios.py --caches warm --remote-cache URL` warms the server from
main, then starts every PR run with an empty local task cache, so each hit has
to come from the server. Results are in `docs/results/scenarios-remote.*`.

- **Same correctness and speed as the local task cache.** Selection, harmless
  passes and caught mutations matched, and every warm median was within 0.3 s
  of the local one (scenario 10: 6.19 s against 6.21 s). In 12a, 38 of 39
  tasks were restored from the server. Loopback adds no network latency, so
  this shows the cache behaves the same, not what a hosted server costs.
- **mise writes only from a push to a protected branch.** On GitHub Actions
  it needs `GITHUB_EVENT_NAME=push`, a branch ref and
  `GITHUB_REF_PROTECTED=true` (GitLab has the equivalent). Anywhere else,
  `read-write` becomes `read-only` and `write-only` turns the remote off, with
  no warning. A developer machine can never write. This lab's `main` is not
  protected, so on GitHub the server would never fill until it is.
- **The stats don't say where a hit came from.** `--task-cache-stats` counts
  local and remote hits together; only an empty local cache proves the remote
  works.
- **On GitHub it would replace the per-project caches.** Jobs would read and
  write the server directly, so the `mise-tasks-<project-key>/` caches go away,
  and a project would share entries with every other. The cost is running the server (`mbx-cache` on S3,
  with OIDC so CI holds no token).

## App groups

`apps/shop` is one app made of three projects in two languages: a Rust API on
the repository-wide `rs-core`, a TypeScript client library only the app uses,
and a TypeScript UI on that client and the repository-wide `ts-ui-kit`. Each
has its own `.config/mise.toml`. The group's own config holds shared `[env]`
and a `test` task that depends on every component's, and CI gives the whole
app one job (`apps/shop`, 10 tests). `docs/CONTRIBUTING.md` has the steps for
adding one; scenarios 16 and 17 check its selection.

mise has no notion of a group, so a group is a task-less directory declared
as a `custom:` project that depends on its components. Seven things needed
handling, none of them visible until tried:

1. **`config_roots` globs match hidden directories.** `apps/shop/*` also
   matched `apps/shop/.config`, which became a project with a copy of the
   group's tasks (`//apps/shop/.config:test`). The glob is
   `apps/shop/[!.]*`.
2. **A directory that is not a project owns nothing.** Before the group was
   declared as `custom:shop`, its `.config/mise.toml` belonged to no project,
   so `--affected` treated it as repository-wide and an edit selected all 20
   projects. `//apps/shop:test` also belonged to no project, so no change
   ever selected it.
3. **The cache key ignores `[env]` from any config but the task's own.** A
   component inherits its group's `[env]`, but changing it gave a cache hit
   with the old value's result (`port=8080` restored after the value became
   9090). The same holds for `[env]` in an `include`d file. Tool versions are
   in the key, so `[tools]` changes are safe; the root's `[env]` is safe only
   because the root config is in every language's input group. This is
   [documented](https://mise.jdx.dev/tasks/caching.html#what-goes-into-the-cache-key):
   other `[env]` reaches the key only through `cache.env` or
   `task_config.global_env`. The root config's `global_env` lists the
   group's variables (`SHOP_API_URL`), which are unset elsewhere, so only the
   group's tasks miss when one changes, and hk's `group_env` step fails when
   a group sets a variable the list lacks. Scenario 17's mutation shows the
   miss: a broken `SHOP_API_URL` fails the client's tests with warm caches.
   (The first fix listed `../.config/mise.toml` in every template's sources,
   which also reran the components for any edit to the group's config.)
4. **`^typecheck` carries nothing from a project without `typecheck`.** The
   client's tests read the API's `routes.json`, and a declared edge selects
   the client when it changes. But the cache key gets upstream sources only
   through `^typecheck`, and a Rust project has no such task, so the client
   would restore a pass for a contract it no longer matches. The client's
   test lists `../api/routes.json` in its sources; scenario 16 shows the
   break caught. The edge is to the whole API project, not the file, so a
   change to `rs-core` now selects the client and UI too (scenario 7).
5. **A component change selected two jobs.** `--affected` selects both the
   component's `test` and the group's, which runs it again. The planner now
   drops any selected task that another selected task's closure contains, so
   the group's job is the only one.
6. **nextest profiles named after the directory collide across groups.** Two
   groups that each have an `api` would share one profile and one report
   path. Profiles are now named after the crate, which a Cargo workspace
   keeps unique, read from `Cargo.toml`: `cargo pkgid` leaves the name out
   when it matches the directory (`…/libs/rs-core#0.1.0`).
7. **Components inherit the group's `[tools]`.** A toolchain in the group's
   config is installed for every component and is in every component's cache
   key, so a Node bump would rerun the Rust API's tests. Toolchains stay in
   the components.

## Tool bumps

Renovate bumps one tool at a time, and each bump used to select all 22
projects: every tool lived either in the root config or in `toolsets/`, and
both are outside every project, so `--affected` treated them as
repository-wide. A bump should cost only the projects that use the tool.

| Bump (scenario)            | Projects selected, before | After                         |
| -------------------------- | ------------------------- | ----------------------------- |
| tombi or hk (18)           | 22                        | 0; tier 1 checks every file   |
| uv (19)                    | 22                        | 7: Python, `scripts`, `release` (1) |
| golangci-lint (20)         | 22                        | 3: Go                         |
| cargo-nextest              | 22                        | 7: Rust, and the shop app     |
| pnpm                       | 22                        | 10: TypeScript, and pulumi-py (1) |
| oxlint, root config (10)   | 22                        | 22                            |

1. These counts, and the 22 projects, include pulumi-py, a Pulumi program
   that packaged both Lambda apps, which was in the measured run. It was
   removed in #230.

What mise does, measured with the task cache:

- **Every resolved tool version is in every task's cache key**, not only the
  tools a task runs: a uv bump missed `py:typecheck`, which runs only ty. A
  tool not yet installed is installed before the key is computed, so a bump
  cannot restore a stale result. Locally, the key also holds the tools in
  your global mise config (56 tools here, 46 in CI), so a laptop never
  shares cache entries with CI.
- **So `toolsets/` did not need to be in `global_inputs`.** Each project's
  toolset is in its tasks' keys already; listing the files there made a uv
  bump miss every Rust, Go and TypeScript task too.
- **Root `[tools]` reach every project's tasks and keys.** A hk or tombi bump
  missed every task, even with `global_inputs` empty. mise has no setting to
  leave a tool out of the key.

The changes:

1. **Lint tools moved to `.config/mise/conf.d/lint.toml`.** mise reads it as
   part of the root config, so hk and its linters work everywhere as before,
   including git hooks. Its directory is in `affected_ignore`, so a bump
   selects no tier-2 jobs.
2. **CI's test jobs disable those tools** (`MISE_DISABLE_TOOLS`, which the
   planner reads from that file). No task there runs them, and with them
   out of the key a bump leaves every result cached.
3. **`mise run lint --base` checks every file when lint tooling changes**:
   the root config, `hk.pkl`, the lint tools or a linter's config. Before, a
   linter bump or a new hk rule was checked only against the files the
   change touched, so a new finding in an untouched file reached main.
4. **mise selects the projects that include a changed toolset.** Since
   mise 2026.12.1, a change to a file a project's config `include`s selects
   that project and its dependents. Before, each toolset file was a
   task-less project that the bottom of each language's graph depended on
   (eight declared edges), and `ci_plan.py` failed the plan for a project
   that could not reach its toolset.
5. **oxlint stays in the root config.** hk's tier-1 step and the TypeScript
   lint tasks both run it, so it cannot be disabled in test jobs, and it must
   select the TypeScript projects. Its bumps still run everything.

The configs of the linters only hk runs (`hk.pkl`, `typos.toml`,
`rumdl.toml`, `ryl.toml`, `tombi.toml`) are in `affected_ignore` too
(scenario 26). The ones project tasks read (`oxlintrc.json`,
`golangci.yaml`, `rustfmt.toml`, `nextest.toml`) are in their language's
input group, and still select every project.

## Security audits

`.github/workflows/audit.yaml` runs on pull requests, pushes to main and
daily. Its one job runs three tasks in turn, and uploads each one's SARIF
report to GitHub code scanning under its own category. They are tasks of the `scripts`
project, so `mise run //scripts:audit-<name>` runs one locally and writes
`reports/audit/<name>.sarif`.

| Category     | Scanner                                          | Reads                              |
| ------------ | ------------------------------------------------ | ---------------------------------- |
| dependencies | `osv-scanner scan source --format sarif`, through hk | every lockfile and `go.mod`    |
| actions      | `jactionlint --format sarif --online=strict`, through hk | the workflows and actions  |
| tools        | `mise audit --monorepo --format sarif`, through hk | every project's mise toolset     |

What had to be worked out:

- **One scanner for every lockfile.** osv-scanner reads `uv.lock`,
  `Cargo.lock`, `pnpm-lock.yaml` and each `go.mod` in one run, in
  seconds and with no language toolchain, so it is a lazy tool next to the
  linters (`.config/mise/conf.d/lint.toml`). It replaced one auditor per
  ecosystem: uv audit (a preview feature), cargo-audit (whose aqua entry
  installs the x86_64 binary on Apple silicon) and govulncheck, which needed
  Go and a script to run it per module. What that gives up is govulncheck's
  reachability: a Go finding now means the module requires a vulnerable
  version, as with Dependabot, not that it calls the vulnerable code.
  `--call-analysis=go` would bring that back, at the cost of installing Go.
- **Dependency findings are at line 1 of their lockfile.** osv-scanner
  reports a vulnerable package against its lockfile with no line, so code
  scanning puts each finding at line 1 and doesn't comment on a pull
  request's diff. Until hk 2.16.0, a script (`.github/scripts/sarif.py`) found the line
  that pins the vulnerable version (`lodash@4.17.20:`, `version = "2.25.0"`
  under its `name`, or `require golang.org/x/text v0.3.0`). On #155, which
  planted lodash 4.17.15 and requests 2.19.0, all 43 findings landed on their
  pinning line and code scanning annotated each one in Files changed (above
  20 alerts its bot posts one summary review instead). That was dropped for
  a simpler setup: lockfiles change through package managers and Renovate,
  rarely by hand, so a comment on the line adds little.
- **The dependency audit runs through hk.** The `osv_scanner` builtin (hk
  2.16.0) is a step of the `audit` hook next to `mise_audit`, and
  `//scripts:audit-dependencies` runs only that step (`--step osv_scanner`),
  so each keeps its own category. hk keeps each advisory's title and
  security severity (jdx/hk#2003, jdx/hk#2005). The builtin passes the
  lockfiles as arguments, so they came off hk's global `exclude`, which no
  step can override; only ryl objected to them (`pnpm-lock.yaml` line
  length), and it now skips that file in `.config/ryl.toml`, as typos does.
- **Findings don't fail the jobs.** An advisory can appear with no code
  change, so failing would block unrelated pull requests. Code scanning
  reports new alerts on a pull request through its own check and comments,
  and the jobs are not part of `ci-ok`. Each task writes its report and
  succeeds whatever it finds (`allow_failure` on its hk step), and fails
  only when its scanner does: hk writes no report and fails when a SARIF
  step fails without printing one (jdx/hk#2006).
- **Pull requests scan only what they change.** Each task is cached on the
  files its scanner reads (its `sources`). Main and the daily run always scan
  (`--task-cache write-only`) and main saves the report; a pull request runs
  `--task-cache read-only`, so one that changes none of those files restores
  main's report in seconds. No planner is needed, and every pull request
  still uploads both categories: skipping one would leave code scanning
  missing a configuration main has, and a restored report matches main's,
  so it adds no alerts. It also keeps an advisory published since main's
  last scan from showing as new on an unrelated pull request.
- **jactionlint's default profile already gates every pull request** through
  hk. The audit adds its online checks (known-vulnerable actions, impostor
  commits, lock drift, release cooldown), with `strict` so a skipped lookup
  fails rather than passing unchecked. The pedantic profile adds only style
  and policy findings here.
- **Most dependency findings repeat Dependabot alerts**, which already cover
  the same lockfiles. What code scanning adds is jactionlint's workflow
  checks and results per pull request.
- **One workflow, so one analysis per category.** Code scanning keys an
  analysis by the workflow file and job as well as the category. While CI
  called `audit.yaml`, CI's uploads (`ci.yaml:audit`) and the daily run's
  (`audit.yaml:audit`) were tracked separately: an alert fixed by a push to
  main stayed open until the next daily run, as both had to stop reporting
  it. So `audit.yaml` now has its own `pull_request` and `push` triggers, and
  every run uploads as `audit.yaml:audit`. Its checks show under the Audit
  workflow rather than CI, and were never part of `ci-ok`.
- **The tools mise pins are audited in one run, through hk.** mise
  2026.12.2 added `mise audit --format sarif` (jdx/mise#16400), which puts
  each advisory on the config line that brings the tool in, and 2026.12.3
  added `--monorepo` (jdx/mise#16437), which checks the root and every
  `config_roots` project in one run, each with the configs it would see.
  The `mise_audit` step of hk's `audit` hook (`.config/hk.pkl`), a
  prototype of a builtin (jdx/hk#1999), runs `mise audit --monorepo
  --no-global` once, and `//scripts:audit-tools` runs the hook. `--no-global`
  keeps the machine's own global tools, and their `file:///Users/...`
  paths, out of the report. Before 2026.12.3 the step ran once per project
  (`workspace_indicator`), and a tool several projects share through an
  `include` was reported at each project's `include` line: 7 alerts for one
  Python advisory. It is now one alert, on the line of `toolsets/python.toml`
  that pins it (jdx/mise#16466). Two catches, both fixed in hk 2.16.0:
  - mise exits 1 both on advisories and on errors, so the step needs
    `allow_failure`, and then a failed run (offline, say) only became an
    `invalid SARIF` parse warning in a passing run, whose empty report would
    close every alert. The task used to fail on any parse warning. Since
    jdx/hk#2006, hk itself fails and writes no `--sarif` report when a SARIF
    step fails without printing one, even with `allow_failure`.
  - Through hk the alerts lost their security severity and titles (jdx/hk#1997).
    Since jdx/hk#2005 hk keeps both, so code scanning shows each advisory's
    title and severity. The alerts still show as tool `hk`.

### Compared with CodeQL

CodeQL also scans the repository (Python, JavaScript/TypeScript, Go, Rust and
Actions, default query suite): through default setup at first, now through
CI (see CodeQL in CI below). It reads the repository's own code, where the
auditors read its dependencies, so the two mostly find different things. A
throwaway pull request (#154) planted one flaw for each, when there was one
auditor per ecosystem; osv-scanner reports the same dependency advisories,
though for Go without govulncheck's reachability:

| Planted flaw                                          | Found by                                                   | CodeQL                                    |
| ----------------------------------------------------- | ---------------------------------------------------------- | ----------------------------------------- |
| requests 2.19.0 (py-agent)                            | uv: 19 advisories                                          | –                                         |
| smallvec 1.6.0 (rs-tool)                              | cargo-audit: RUSTSEC-2021-0003                             | –                                         |
| lodash 4.17.15 (ts-cli)                               | osv-scanner: 5 CVEs                                        | –                                         |
| x/text 0.3.7, `ParseAcceptLanguage` called (go-common) | govulncheck: 3 advisories in go-common and go-cli          | –                                         |
| Go: shell command from an HTTP query (go-service)     | –                                                          | `go/command-injection` (critical)         |
| Rust: password printed (shop-api)                     | –                                                          | `rust/cleartext-logging` (high)           |
| Python: `shell=True` on a Lambda event (py-lambda)    | –                                                          | **missed**                                |
| TypeScript: `eval` of a Lambda event (ts-lambda)      | –                                                          | **missed**                                |
| Workflow: `pull_request_target`, checks out and runs the PR, title in a script | jactionlint: 7 rules (`dangerous-triggers`, `template-injection`, `artipacked`, `excessive-permissions`, `unpinned-uses`, `missing-timeout`, `concurrency-limits`) | `actions/untrusted-checkout`, `actions/code-injection` (both critical) |

- **Complementary, not overlapping.** No auditor finds a flaw in the code
  itself, and CodeQL finds no vulnerable dependency.
- **CodeQL does not treat a Lambda handler's event as untrusted input**, so
  the Python and TypeScript injections went unreported. An HTTP request (Go)
  is modelled; a function that AWS calls with outside data is not.
- **Actions is the only overlap.** Both caught the dangerous trigger and the
  injection. jactionlint also reported the hygiene rules, and hk already
  fails a pull request on all of them before code scanning sees it.
- **Cost.** Under default setup, CodeQL's pull request run took 42–55 s per
  language and 140 s for Rust, in parallel, on every pull request: it has no
  affected selection. The audit jobs took 45–57 s each.
- **Setup quirk.** Default setup scanned neither open pull request until a
  new commit was pushed: reopening and marking ready for review did not
  start it. It reports under `refs/pull/<n>/head`, where the auditors'
  `pull_request` uploads go under `refs/pull/<n>/merge`.

### CodeQL in CI

Default setup is off (#159), and CI's `codeql` job runs CodeQL instead, one
matrix entry per language whose code the change touches
([ADR 27](adr/0027-run-codeql-only-for-toolchains-whose-code-changed.md)):

- **Languages come from the changed files' extensions**
  ([ADR 33](adr/0033-choose-codeql-languages-by-file-extension.md)): `.py`
  and `.pyi`, `.rs`, `.go`, and `.js`, `.jsx`, `.mjs`, `.cjs`, `.ts`,
  `.tsx`, `.mts` and `.cts` (`javascript-typescript`), in a project or not. A changed workflow or
  action adds `actions`. Manifests, root config, toolsets, lockfiles and
  dependents add nothing, so a workflow-only change (#258) scans only
  `actions`, where it scanned all five before, and a build backend bump
  (#270) scans nothing.
- **A push to main scans what the push changed; the weekly refresh scans
  every language.** The push still tests everything. A pull request uploads
  nothing for a language it skips, so main's analysis stands.
- **Build modes.** Every language uses `none` except Go, which has no `none`
  mode: its job loads `toolsets/go.toml` as mise's global config and
  installs only its Go, so `autobuild` finds the toolset's Go through mise.
  It caches that Go under `mise-v6-codeql-go/` and the toolset file's hash,
  so a Go bump saves a new entry and main's prune deletes the old one.
- **Cost.** The full run in #159 took 38–60 s per language and 116 s for
  Rust. A docs-only change now runs no CodeQL job; under default setup it ran
  five.
- **Not in ci-ok**, like the audits.

## Deployments

Released apps deploy through Deploy pull requests that move a pinned
version through a Chain of environments
([ADR 25](adr/0025-deploy-released-apps-through-deploy-pull-requests.md)).
The shop deploys to Cloudflare Workers with Pulumi, in `staging` then
`production`; pages-site deploys to GitHub Pages, in `production` only. It
was built as a 9-layer stack (#243, #244, #246–#251, then this layer), each
building and passing on its own.

How it fits the pipeline:

- **Environments are a project with no edges to apps.** `environments/` is
  `custom:environments`, whose `test` validates every Deployment. A pin bump
  selects only it, and an app change selects nothing there, so a Deployment
  changes only when its pin does. A library change still reaches
  Deployments, through a release of every app that uses it and then a Deploy
  pull request.
- **Infrastructure is a component of its app.** The shop's Pulumi program,
  `apps/shop/infra`, is a Python component of the group, so a change to it
  selects the shop's one job, and it is released and promoted like the
  app's code. Shared Pulumi code is the library `libs/cloudflare-worker`.
- **The preview is part of `ci-ok`.** CI's plan says whether a pull
  request changes a `deployment.toml`, and only then does `ci.yaml` call
  the preview workflow, naming no app. `ci-ok` then needs it to succeed,
  so a failed preview blocks manual merges and auto-merge alike.
  `deployment.yaml` runs one Deployment's preview, deploy or drift
  check, with its follow-up jobs
  ([ADR 36](adr/0036-cache-tasks-per-project-and-preview-only-changed-deployments.md)).
- **The bot runs from the pinning commit, the app from its release.** Only
  the app's task runs in a worktree of the release tag, so a fix to the
  deploy tooling reaches every app at once and no environment runs `main`'s
  app code. A release from before the app had deploy tasks can't deploy.
- **Secrets are committed, encrypted; GitHub holds one key per
  environment.** A Deployment's tasks get their secrets from its secrets
  file, `fnox.toml`, age-encrypted to the GitHub environment's
  `FNOX_AGE_KEY`, its only secret. The workflows name that one secret, and
  an app with no secrets file, such as pages-site, needs no key at all. A
  secrets file is data in `custom:environments`, so changing one selects
  only the environments check.

The scenarios that prove the shortcuts (one run each, warm caches):

| #   | Change                                     | Expected selection                  | Selection | Mutation | Warm   |
| --- | ------------------------------------------ | ----------------------------------- | --------- | -------- | ------ |
| 27  | staging's shop pin (a Deploy pull request) | `custom:environments`               | exact     | caught   | 1.2 s  |
| 28  | shop's `infra` component                   | shop-infra, shop                    | exact     | caught   | 8.7 s  |
| 29  | `libs/cloudflare-worker`                   | cloudflare-worker, shop-infra, shop | exact     | caught   | 10.0 s |
| 30  | a Deployment's secrets file                | `custom:environments`               | exact     | caught   | 1.5 s  |

Scenario 27's mutation pins a version with no release tag, which the
environments check fails. Scenario 28's binds the web Worker to itself
instead of its environment's API, which the shop's infra tests (Pulumi's
mock runtime) fail. Scenario 29's makes every Worker version drop the
bindings it is given, which those tests fail too. Scenario 30's puts a
plain-text secret at the top of a secrets file, which the environments
check fails.

What had to be worked out:

1. **Pulumi reads a missing `--config-file` as empty config**, and a
   relative one from the program's directory. The templates pass an
   absolute path and fail first if the file is missing.
2. **Plain `pulumi preview --expect-no-changes` doesn't read the cloud**, so
   it can't see drift. The drift check runs
   `pulumi refresh --preview-only --expect-no-changes`.
3. **A Pulumi-owned Worker breaks per-Worker tokens.** A replaced Worker
   gets a new ID, which its tokens are keyed on, and `destroy` would need
   rights the tokens don't have. Setup creates Workers once; Pulumi manages
   only their versions and deployments.
4. **A token made with an API token can't hold `Account API Tokens Write`**,
   so setup mints the parents with the Global API Key, which the maintainer
   rotates afterwards.
5. **Per-Worker scoping in one account isn't a boundary.** A parent with
   `Account API Tokens Write` can manage every account token and mint
   children beyond its scope. Environments are separated by their GitHub
   environments; real production would use an account per environment.
6. **Stacks need their organisation.** CI's OIDC login gets a personal token
   scoped to the `kerson` organisation, and every stack is qualified
   `kerson/<environment>`, so a local login with another default
   organisation can't act on a same-named stack.
7. **A preview comment escapes Actions' masking.** The bot masks every
   secret value in the task's output itself, before it reaches the job's
   log or the preview comment: the values come from a file rather than
   GitHub's secrets, so Actions doesn't know them. It doesn't register them
   with `::add-mask::`, the usual way: that means printing each value,
   which CodeQL flags, and the bot's own masking covers the output anyway,
   the comment included.
8. **`toJSON(secrets)` is excessive secrets exposure.** Handing a job every
   secret of its GitHub environment kept the workflows from naming any, but
   CodeQL flags it (`actions/excessive-secrets-exposure`), and any
   repository secret added later would reach every deploy task. Each
   environment now holds one key, and the secrets are committed, encrypted
   to it, with post-quantum age keys, since the ciphertexts are public.
9. **fnox fails open on a key it can't use.** With a wrong or missing key
   it warns and exports no secrets, exit 0, so the bot always sets
   `FNOX_IF_MISSING=error`, and checks for the secrets file itself, as
   `fnox -c` fails on a missing one. It also points `FNOX_CONFIG_DIR` at an
   empty directory, so no global fnox config joins in.
10. **A Deploy pull request's CI must not be cancelled.** A cancelled
    preview could leave the Pulumi stack locked, so `ci.yaml` no longer
    cancels runs on Deploy pull requests, and every job of one Deployment
    queues in one concurrency group.

When this was written, nothing had deployed on GitHub yet: real runs
wait on each Deployment's `//deploy:setup`, and the shop's secrets files on
the setup runs that write them.

## Known gaps and risks

- **Experimental mise features.** `--affected`, the artifact cache, input
  groups, `global_inputs`, `[deps]` and `task_config.cascade` are all
  experimental, so flags and output may change. `ci_plan.py` reads
  `--affected-json`, and its tests pin the format it expects.
- **Edges no manifest shows.** A project that reads another project's files
  needs a declared edge, or CI silently skips it.
- **Root dependency groups select every Python project.** mise attributes
  `uv.lock` changes to workspace members, and the virtual root is not one,
  so a package only a root dependency group pulls in selects every Python
  project when it changes (scenario 12c). Declaring a group in each member
  that uses it would narrow that, at the cost of repeating it.
- **Cache poisoning.** PRs never write shared caches, so a bad entry can come
  only from main. The task cache assumes deterministic tasks; a test that
  reads the clock, the network or undeclared files must not be cached.
- **Cache steps fail silently.** `actions/cache` treats a bad path as a
  warning, and a save that saves nothing still passes. Check that main
  actually wrote each cache (`gh api repos/{owner}/{repo}/actions/caches`)
  after changing a path.
- **An entry only PRs use can still age out.** PRs use entries but never
  save, so an entry stays only while jobs on main hit it. The weekly refresh
  covers every current entry; if it stops running, entries for projects main
  has not touched in 14 days go, and the next PR that needs them rebuilds
  them.
- **Providers do not see their project's tools or environment.** They run
  with the root's (fix 15), so anything else a provider needs from its
  project must be passed explicitly.
- **tsrs is a beta.** `TS_CHECKER=tsc` falls back without other changes.
- **The `--affected-explain` header** reads `HEAD~1...HEAD` when only
  uncommitted changes count. Cosmetic.
- **Global pre-commit hooks can rewrite test fixtures.** A typos fix turned the
  docs mutation's misspelling into the right word; the fixture now builds the
  word at run time.

## Self-hosted runners with persistent disks

- Keep `target/`, `GOCACHE`, the uv cache and the pnpm store on disk instead
  of moving them through `actions/cache`; restore and save time goes to zero.
- Use mbx with the `local` backend, or `remote` on S3, to share compiled crates
  across every checkout and branch. Locally that made a build from an empty
  `target/` about 12 times faster.
- Point mise's remote task cache (`task.cache.remote_url`, with the
  `mbx-cache` server on S3) at the same store. Only protected-branch pushes
  write, so PRs on any machine reuse main's results.
- A runner that keeps state between jobs can carry a bad entry forward. Keep
  PR jobs read-only there too, and give each trust level its own namespace.

## Reproducing

```sh
mise run '//...:test'                                       # everything
mise run lint --base main                                   # tier 1, as CI runs it
mise run //scripts:plan -- --base main                      # CI's matrix
uv run scripts/scenarios.py                                 # correctness and timings
uv run scripts/scenarios.py --caches warm --remote-cache URL  # against a remote task cache
uv run scripts/bench.py                                     # tool comparisons
mise run //scripts:test                                     # planner unit tests
```
