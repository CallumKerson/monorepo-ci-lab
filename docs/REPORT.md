# Report: fast, correct PR CI for a polyglot monorepo

## Summary

- **Use `mise run --affected` for tier 2.** It selected exactly the expected
  projects in all 15 scenarios and caught every breaking mutation. hk's
  `workspace_indicator` missed 6 of 11 mutations: every break that only a
  dependent project can see.
- **Tier 1 runs through hk on the changed files only**, with no language
  toolchain installed. A docs-only change takes about 0.6 s and selects no
  tier-2 work.
- **mise's artifact cache does the rest.** With the caches a main run leaves
  behind, a full run (any root config change) drops from about 13 s to 4.8 s
  here, and an empty re-push costs 0.5 s.
- **Four fixes were needed to make it correct.** Each is in the config with a
  comment; see [What had to change](#what-had-to-change).
- **Not yet measured:** anything that needs GitHub's runners (job topology,
  mbx vs rust-cache over the Actions cache, the remote task cache). The
  workflow has a `workflow_dispatch` input for each; push the repository and
  run them.

All timings are local, on an Apple silicon Mac, with each pipeline run in a
fresh clone at a fixed path, like a CI runner. They show relative cost, not
GitHub wall-clock time, which adds runner start-up, checkout and tool
installation.

## Tool versions

| Tool                        | Version                                |
| --------------------------- | -------------------------------------- |
| mise                        | 2026.11.11 locally; CI pins 2026.11.13 |
| hk / pkl                    | 2.13.0 / 0.33.1                        |
| Python / uv / ruff / ty     | 3.14.10 / 0.13.9 / 0.17.6 / 0.0.107    |
| pytest / pulumi             | 9 / 3.277.0                            |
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
rust-cache 2.9.3, mr-boxington-action 1.7.4.

## How the pipeline works

| Tier              | Runs                                                                                                        | Selected by                                                              |
| ----------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| 1. File-local     | hygiene checks, typos, rumdl, tombi, ryl, pkl, jactionlint, ruff, oxfmt, oxlint (syntax), gofmt, rustfmt    | `hk check --from-ref <merge base> --to-ref HEAD`                         |
| 2. Project-level  | ty + pytest; tsrs + type-aware oxlint + vitest; golangci-lint + go test; clippy + nextest                    | `mise run --affected test`; each `test` depends on its project's checks  |
| 3. Within-project | Go's test cache; mise's per-task artifact cache                                                             | content hashes                                                           |

`.github/workflows/ci.yml` has four jobs:

1. **plan** finds the merge base (`git merge-base origin/$BASE_REF HEAD` for a
   PR, the merge group's base SHA in a merge queue, none on main, which means
   a full run). It logs `--affected-explain`, then runs
   `scripts/ci_plan.py`, which asks mise for the affected tasks and their
   whole closure (`mise run --dry-run`) and groups them into a matrix with the
   tools each group needs. The script keeps no project list, only which tools
   each ecosystem needs.
2. **tier1** installs only standalone binaries (no Python, Node, Go or Rust)
   and runs hk on the changed files.
3. **tier2** runs one job per group and installs only that group's tools. A
   group that depends on another language gets those tools too: the Python
   group installs Node when pulumi-py is selected, because pulumi-py's checks
   run ts-lambda's type check first. `MISE_AUTO_INSTALL=false` makes a
   missing tool fail the task rather than quietly installing the whole
   toolset.
4. **ci-ok** always runs and fails if any needed job failed or was cancelled.
   It is the only required check, so skipped jobs never block a merge.

Pushes to main run everything and are the only runs that save caches. Pull
requests restore caches and use the mise task cache read-only.

## Correctness

Each scenario runs as a mutation (`scripts/scenarios.py`): a harmless change
must pass and select exactly the expected projects, and a breaking change must
fail. Raw results are in `results/`.

| #   | Change                                   | Expected selection                       | `--affected` selection | `--affected` mutation | `workspace_indicator` mutation |
| --- | ---------------------------------------- | ---------------------------------------- | ---------------------- | --------------------- | ------------------------------ |
| 1   | py-agent file                            | py-agent                                 | exact                  | caught                | caught                         |
| 2   | py-common signature (breaks py-cli)      | py-common, py-cli, py-lambda, pulumi-py  | exact                  | caught                | **not caught**                 |
| 3   | ts-core export (breaks web-ui, ts-cli)   | all 5 TS projects, pulumi-py (1)         | exact                  | caught                | **not caught**                 |
| 4   | ts-ui-kit prop (breaks web-ui)           | ts-ui-kit, web-ui                        | exact                  | caught                | **not caught**                 |
| 5   | ts-lambda handler (breaks pulumi-py)     | ts-lambda, pulumi-py                     | exact                  | caught                | **not caught**                 |
| 6   | go-common signature (breaks go-cli)      | go-common, go-cli                        | exact                  | caught                | **not caught**                 |
| 7   | rs-core signature (breaks rs-cli)        | rs-core, rs-cli                          | exact                  | caught                | **not caught**                 |
| 8   | rs-tool failing test                     | rs-tool                                  | exact                  | caught                | caught                         |
| 9   | docs spelling                            | none (tier 1 only)                       | exact                  | caught                | caught                         |
| 10  | root `mise.toml`                         | everything                               | exact                  | n/a                   | n/a                            |
| 11  | `pnpm-lock.yaml`, ts-cli dependency only | ts-cli; all TS acceptable                | acceptable (2)         | n/a                   | n/a                            |
| 12a | `Cargo.lock`                             | everything                               | exact                  | n/a                   | n/a                            |
| 12b | `uv.lock`                                | everything                               | exact                  | n/a                   | n/a                            |
| 13  | `apps/rs-tool/Cargo.toml`                | rs-tool                                  | exact                  | caught (3)            | caught                         |
| 14  | py-agent and go-service                  | py-agent, go-service                     | exact                  | caught                | caught                         |
| 15  | empty commit (no-op re-push)             | none                                     | exact                  | n/a                   | n/a                            |

1. ts-lambda depends on ts-core, and pulumi-py on ts-lambda, so pulumi-py is a
   real transitive dependent.
2. mise narrows `pnpm-lock.yaml` changes by importer, but this change moved
   an entry in the shared `packages:` section that every TS project resolves
   through, so mise selected every TS project and, through ts-lambda,
   pulumi-py. That is the safe answer.
3. An unparsable `Cargo.toml` stops mise from building the graph. The plan job
   fails, and so does `ci-ok`: the pipeline fails closed.

## Timings

Median of 3 runs, in seconds, of tier 1 plus tier 2 for the harmless change.
"Warm" restores what a run on main leaves (mise task cache, `GOCACHE`, cargo's
`target/`) read-only; "cold" has none of those. Package stores (uv, pnpm,
cargo registry) are warm in both, as `actions/cache` restores them.

| #   | Change                | `--affected` warm | `--affected` cold | `workspace_indicator` warm |
| --- | --------------------- | ----------------- | ----------------- | -------------------------- |
| 1   | py-agent              | 1.25              | 1.26              | 1.37                       |
| 2   | py-common             | 2.61              | 2.96              | 1.36                       |
| 3   | ts-core               | 3.72              | 3.74              | 2.09                       |
| 4   | ts-ui-kit             | 2.36              | 2.51              | 2.31                       |
| 5   | ts-lambda             | 3.10              | 3.16              | 2.04                       |
| 6   | go-common             | 1.99              | 4.54              | 1.82                       |
| 7   | rs-core               | 1.67              | 6.01              | 1.77                       |
| 8   | rs-tool               | 1.38              | 3.79              | 1.65                       |
| 9   | docs                  | 0.57              | 0.57              | 0.93                       |
| 10  | root `mise.toml`      | 4.76              | 13.15             | 0.95 (4)                   |
| 11  | `pnpm-lock.yaml`      | 1.76              | 3.72              | 0.89 (4)                   |
| 12a | `Cargo.lock`          | 2.45              | 13.27             | 0.88 (4)                   |
| 12b | `uv.lock`             | 2.49              | 13.10             | 0.90 (4)                   |
| 13  | rs-tool `Cargo.toml`  | 1.40              | 3.78              | 0.94                       |
| 14  | py-agent and go-service | 2.04              | 6.63              | 2.11                       |
| 15  | empty commit          | 0.53              | 0.53              | 0.88                       |

4. Fast because it is wrong: no project owns the changed file, so hk runs
   nothing, and a toolchain bump or lockfile change goes unchecked.

What the numbers say:

- Python and TypeScript cost about the same warm and cold: their checks are
  fast, so most of the time is the install step (`uv sync`, `pnpm install`)
  and process start-up.
- Go and Rust are where caches pay: cold Rust runs take 3.5–6 s against
  1.4–1.7 s warm, and the full runs (10, 12a, 12b) drop from about 13 s to
  2.4–4.8 s.
- The mise task cache turns unchanged dependents into hits: in scenario 12a,
  every Python, TS and Go task restored its result and only Rust ran.

## Comparisons

Raw numbers: `results/bench.json`, from `scripts/bench.py`.

- **Project selection: `--affected` over `workspace_indicator`.** The latter
  missed 6 of 11 mutations (table above). It is in the workflow only as the
  `selection: wsi` variant, and never gates a merge.
- **Rust cache: rust-cache for now; measure mbx on GitHub.** Locally, clippy
  over the workspace from an empty `target/` took 0.23 s with a warm mbx store
  and 2.75 s without. On GitHub, mbx-action's default `github` backend
  transports the `target/` tree, much as rust-cache does, so the gap will be
  smaller. Run the workflow with `rust_cache: mbx` to measure it.
- **cargo-hakari: adopt when the Rust workspace grows.** Building rs-tool and
  then rs-cli one at a time, as the per-crate tasks do, compiled `serde_core`
  twice with different features; with hakari, once. At this size the wall time
  is the same (4.4 s). Adopting it means a `workspace-hack` crate and
  `cargo hakari generate --diff` in CI to keep it current.
- **Job topology: not measurable locally.** `ci_plan.py --topology auto`, the
  default, fans out only at 8 or more tasks. Below that, one extra runner
  start-up with checkout and mise-action likely costs more than the work.
  Measure with the `topology` input.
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
2. **The pnpm providers run one at a time**, chained with `depends`. Five TS
   projects each run `pnpm install` on the same workspace, and run together
   they failed about one cold run in six (`Failed to write shim file`). uv
   locks its environment, so the uv providers can run in parallel.
3. **`golangci-lint run --allow-parallel-runners`.** mise runs the Go lint
   tasks in parallel, and golangci-lint otherwise exits with `parallel
   golangci-lint is running`.
4. **No `name` in the root `package.json`.** With one, mise makes the
   repository root a Node project, which then owns every root file, so root
   config changes no longer select everything.

Three more details of mise worth knowing:

- `mise run a b` passes `b` to `a` as an argument. Separate tasks with `:::`,
  as `ci_plan.py` does.
- A file outside every project selects every project, so `docs/` is a
  task-less project (`custom:docs`); otherwise a docs-only change would run
  everything.
- Projects see the root's input groups only with
  `[task_config] cascade = true`.

## Declared edges

| Edge                             | Declared in the root `mise.toml`                  | Why mise cannot infer it                                |
| -------------------------------- | ------------------------------------------------- | ------------------------------------------------------- |
| go-cli → go-common               | `[monorepo.projects."go:…/go-cli"]` `depends_add` | mise does not read `require` in `go.mod`                |
| pulumi-py → ts-lambda, py-lambda | `[monorepo.projects."uv:pulumi-py"]` `depends_add` | pulumi-py reads their source files; no manifest says so |

`docs/CONTRIBUTING.md` explains how to declare one and prove it with a
scenario.

## Caching

| Cache                                     | Key                                         | Saved by       |
| ----------------------------------------- | ------------------------------------------- | -------------- |
| mise tools                                | mise-action, per group                      | main           |
| mise task cache                           | `mise-tasks-<group>-<sha>`, prefix restore  | main           |
| uv cache                                  | `uv.lock` hash                              | main           |
| pnpm store                                | `pnpm-lock.yaml` hash                       | main           |
| Go build and test cache, modules, golangci-lint | `go.sum` hashes + SHA, prefix restore | main           |
| Rust                                      | rust-cache (`save-if`) or mbx-action        | main           |

The task cache keys each task on its source contents, the config that defines
it, tool versions, the operating system, and the keys of the tasks it depends
on. Upstream sources reach a dependent's key through `^typecheck` (Python, TS)
and `^lint` (Go, Rust), so a cached pass cannot survive a change in a
dependency.

## Known gaps and risks

- **Experimental mise features.** `--affected`, the artifact cache, input
  groups, `global_inputs`, `[deps]` and `task_config.cascade` are all
  experimental, so flags and output may change. `ci_plan.py` parses
  `--affected-json` and the dry-run output, and its tests pin the format it
  expects.
- **Edges no manifest shows.** A project that reads another project's files
  needs a declared edge, or CI silently skips it.
- **Over-selection.** `uv.lock` and `Cargo.lock` changes select every project
  in every language; mise attributes only `pnpm-lock.yaml` changes. A root
  `README.md` would too, so keep prose in `docs/`.
- **Cache poisoning.** PRs never write shared caches, so a bad entry can come
  only from main. The task cache assumes deterministic tasks; a test that
  reads the clock, the network or undeclared files must not be cached.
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
uv run scripts/scenarios.py                                 # correctness and timings
uv run scripts/scenarios.py --variant wsi --caches warm --runs 1
uv run scripts/bench.py                                     # tool comparisons
mise run //scripts:test                                     # planner unit tests
```
