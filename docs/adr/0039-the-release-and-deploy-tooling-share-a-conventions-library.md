# 39. The release and deploy tooling share a conventions library

Date: 2026-12-12

## Status

Accepted. Amends
[ADR 21](0021-libraries-are-shared-apps-are-not.md) and
[ADR 32](0032-release-without-a-merge-queue-and-call-github-through-gh.md).

## Context

`release/release.py` had become the repository's shared library. The
deploy bot and `deploy/setup.py` imported about a dozen of its helpers:
`run`, `gh`, `emit`, `repository`, `App`, `apps`, `tag`, `tag_commit`,
`changelog_sections`, `heads_release` and more. Making that work took a
declared edge from `custom:deploy` to `custom:release`, a `PYTHONPATH`
entry, and release's files in the deploy tests' `sources`.

The conventions themselves were split too. `tag()` existed, but
`cliff()`, `next_version` and `heads_release` each restated the tag
format, and `release_commit` matched the release pull request's title with
a regular expression of its own.

ADR 21 says libraries are for apps to share. A project beside `release/`
and `deploy/` was considered, but a library fits better: mise sees a uv
dependency without a declared edge, and the task cache follows it through
`typecheck`.

## Decision

- **`libs/release-conventions`** (package `release_conventions`) owns the
  repository's conventions: what an app is (`App`, `apps()`), the tag
  format (`tag`, `tag_pattern`, `tag_version`), the release pull request's
  title, the changelog heading (`changelog_heading`, `heads_release`,
  `changelog_sections`), and the helpers `run`, `gh` and `emit`. Its fake
  `gh` for tests is `release_conventions.fake_gh`.
- **`release/` and `deploy/` are uv workspace members** whose
  `pyproject.toml` depends on it. That manifest edge replaces the declared
  edge, the `PYTHONPATH` entry and the cross-project `sources`. Their test
  tasks depend on `^typecheck`, so the library's code is in their cache
  keys ([ADR 4](0004-declare-edges-mise-cannot-infer.md)).
- **Amends ADR 21:** shared tooling may depend on libraries too. Apps
  still may not be depended on.
- **Amends ADR 32:** the one `gh()` helper lives in the library, not in
  `release.py`.
- `.github/scripts` stay separate: they are workflow code with no project
  dependencies, and their own `gh` and output helpers are a few lines.
- The two changelog walks stay separate: `release_notes()` returns one
  section, and `deploy.notes()` collects a range at a ref. Only the parsing
  helpers moved.

## Consequences

- The deploy bot no longer depends on the release tool, and a change to
  `release.py` selects only `uv:release`.
- No app depends on the library, so changing it releases nothing. It
  selects `release/`, `deploy/` and `environments/`, which scenario 33
  proves.
- The release and deploy tasks run in the uv workspace's environment, with
  `uv run --frozen`, instead of `--no-project`.

## Links

- [#294](https://github.com/CallumKerson/monorepo-ci-lab/issues/294): give
  the repo conventions a module of their own
