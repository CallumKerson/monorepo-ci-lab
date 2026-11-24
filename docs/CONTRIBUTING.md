# Contributing

## Checks

- `mise run '//...:test'` runs every project's type checks, lint and tests.
- `mise run --affected test` runs them only for the projects your branch
  changes, plus every project that depends on them.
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

Nothing else is needed for these.

### Dependencies you must declare

- **Go**: mise does not read `require` in `go.mod`. When a Go module imports
  another module in this repository, add an edge in the root `.config/mise.toml`:

  ```toml
  [monorepo.projects."go:example.com/mono/apps/my-app"]
  depends_add = ["go:example.com/mono/libs/my-lib"]
  ```

- **Across languages, or through files**: when a project reads, packages or
  tests another project's files (as `infra/pulumi-py` does with the Lambda
  handlers in `apps/ts-lambda` and `apps/py-lambda`), declare the edge the same
  way:

  ```toml
  [monorepo.projects."uv:pulumi-py"]
  depends_add = ["node:@mono/ts-lambda", "uv:py-lambda"]
  ```

  The project IDs come from `mise tasks graph`. A changed file in a project
  now selects every project that depends on it, and the dependent's
  `typecheck` task runs the upstream project's `typecheck` first (`^typecheck`),
  which also puts the upstream project's sources into the dependent's cache
  key.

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

- Put the project under `libs/`, `apps/` or `infra/`, with a
  `.config/mise.toml` whose tasks extend the shared templates in the root
  `.config/mise.toml` (for example `extends = "py:test"`). The config root
  globs pick it up. Its `include` paths resolve from the `.config/` directory
  (`../../../toolsets/python.toml`), but every other relative path, such as a
  `[deps]` provider's `dir` or a task's `sources`, resolves from the project
  directory.
- A file that belongs to no project, at the repository root or in a new
  top-level directory, selects every project. That is deliberate for shared
  configuration. For a directory of files that no task reads, add a task-less
  project as `docs/` does (`[monorepo.projects."custom:docs"]`).
