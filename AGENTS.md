# monorepo-ci-lab

A polyglot monorepo (Python, TypeScript, Go, Rust) for working out fast,
correct pull request CI with mise and hk. The pipeline in
`.github/workflows/ci.yaml` is the thing being built; the apps and
libraries are a realistic test bed for it.

Use the terms in `GLOSSARY.md`. The decisions behind the layout, CI and
releases are ADRs in `docs/adr/`: read the ones that touch an area before
changing it.

## Where things go

- `libs/` holds shared libraries and `apps/` the apps. Apps share code
  only through `libs/`; hk's `project_boundaries` step fails an
  app-to-app dependency.
- Every top-level directory in `apps/` is an app with its own release
  (ADR 23), so code that shouldn't be released doesn't go there.
- A language's tools go in `toolsets/<language>.toml`, tools only hk runs
  in `.config/mise/conf.d/lint.toml`, and linter configs in `.config/`,
  except arbitre's, `.github/arbitre.yaml`: its pedantic profile checks the
  workflows, and warnings fail too.
- Workflow steps stay one call each: logic goes in `.github/scripts`, a
  local action or a mise task.
- The pinned `affected` action plans CI. `.github/scripts/ci_metadata.py`
  applies the lab's CodeQL and preview policy to its outputs.
  `scripts/` (scenario harness, benchmarks, audits) and `deploy/` (the
  deploy bot) are projects with their own tests. `deploy/conventions.py`
  owns what an app is and how releases are named (tags, changelog
  headings), so put such a convention there, not in `deploy.py`.
- The release actions of mise-monorepo-actions make releases (ADR 41), so
  change how they work there. An app is released only if it has the
  `next-version` and `prepare-release` tasks (`docs/CONTRIBUTING.md`,
  Releases).
- `environments/` holds one directory per Deployment
  (`environments/<environment>/<app>/`), and is one project whose `test`
  validates them all. Pins change only through Deploy pull requests
  (ADR 25); a deployable app's Pulumi program is a component of its app.
- A deploy task's secrets live age-encrypted in its Deployment's
  `fnox.toml`, written by `//deploy:setup`; each GitHub environment holds
  only `FNOX_AGE_KEY`. Never add a workflow step that hands a job other
  secrets, and never commit a private key or a plain-text secret.

`docs/CONTRIBUTING.md` has the steps for adding a project, app group,
declared edge, tool or release artefact. Follow it when adding any of
those.

## Before committing

1. `mise run fmt`
2. `mise run lint --base origin/main`
3. `mise run test:affected`: type checks, lint and tests for the projects
   changed since `main` and everything that depends on them.

When a change touches selection, caching or the planner, also run the
scenarios it affects:
`uv run scripts/scenarios.py --only <id> --runs 1 --caches warm`. Every
shortcut in selection or caching needs a scenario that proves it (ADR 3).
CI doesn't run the scenarios (ADR 26), so running them is up to you.

To run several tasks in one `mise run`, separate them with `:::`. Without
it, mise passes the next name to the first task as an argument.

## Selection

- CI checks the projects `mise run --affected` selects from the merge
  base, one job per project, and `ci-ok` is the only required check.
- mise finds edges in the workspace manifests. A dependency through files
  or across languages needs `depends_add` in `.config/mise.toml`, or CI
  silently skips the dependent.
- A file outside every project selects every project. A file no task
  reads goes in `[monorepo].affected_ignore`.

## Shared tooling

Shared tooling (the planner, release and deploy tooling, workflows, hk
steps, root templates) works by convention, never by knowing a project
(ADR 24). When a plan or spec adds or changes shared tooling, check that
adding a project, or moving one to another language or platform, would
change only that project's files. Put specifics in the project's tasks, a
template, a toolset or a library.

## Releases

Commit types decide releases: `feat`, `fix`, `perf` and `revert` release
every app whose directory, or any project it depends on, the commit
touches. Use `build`, `refactor` or `chore` for groundwork that shouldn't
release. Release pull requests write `CHANGELOG.md` files and versions.

## Decisions

A change that reverses or extends a decision gets a new ADR that
supersedes or amends the old one; the old one changes only its status.
`docs/adr/README.md` has the process and template.

## Agent skills

### Issue tracker

GitHub Issues on `CallumKerson/monorepo-ci-lab`, via `gh`. See
`docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Rust style

The Google Rust Style Guide, with every rule in shared root config. See
`docs/agents/rust-style.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the root. See
`docs/agents/domain.md`.
