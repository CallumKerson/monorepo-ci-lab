# 14. Release each app through its own release pull request

Date: 2026-11-27

## Status

Accepted, amended by [ADR 32](0032-release-without-a-merge-queue-and-call-github-through-gh.md)
and [ADR 41](0041-release-with-the-release-actions.md).

## Context

Apps in this repository are released; libraries in `libs/` are internal
and never are. A fix in a library therefore has to release every app that
uses it, in any language. Releases should go through pull requests, so a
person decides when an app ships and reviews its changelog first, and each
app should ship at its own pace.

The tools considered:

- **release-please** has the right pull request flow, but cascades to
  dependents only through its `node-workspace` and `cargo-workspace`
  plugins. It has no uv plugin and no Go graph, and `additional-paths`,
  which would let an app count commits under `libs/`, was never merged
  (googleapis/release-please#2336, #2534).
- **Sampo** bumps dependents across ecosystems, but reads changeset
  files rather than conventional commits, and doesn't support Go.
- **knope** updates every manifest format, but doesn't release
  dependents.
- **cocogitto** would have needed upstream changes to fit.
- **A bespoke release bot** could do everything, but would be one more
  tool to build and maintain.

mise already knows the cross-language project graph
([ADR 1](0001-select-projects-with-mise-affected.md),
[ADR 4](0004-declare-edges-mise-cannot-infer.md)), and git-cliff can
render a changelog for any set of paths. A prototype with git-cliff and a
short script released the right apps in every case tried.

## Decision

Releases are made by `release/release.py`, using git-cliff and the
`.github/workflows/release.yaml` workflow:

- Each push to `main` opens or updates `chore(release): <app> v<version>`
  on branch `release/<app>`, for every app with unreleased changes. It
  updates the app's `CHANGELOG.md` and version, and the pull request's
  description is the new changelog section.
- An app's release covers its own directory and every project it depends
  on in mise's project graph (`mise tasks graph --json`), transitively.
- `feat`, `fix`, `perf` and `revert` commits release an app; other types
  don't. On 0.x, a breaking change bumps the minor version, as
  release-please does.
- Merging the pull request releases the app. The others stay open.
- In a merge queue, a queued release pull request is left alone, and CI's
  `release` job fails a group whose release pull request missed a change
  merged ahead of it, so a release never ships code its changelog doesn't
  list.

## Consequences

- A library fix updates the release pull request of every app that uses
  it, and the edges that drive `--affected` also decide releases.
- Commit types matter: a squash-merged `feat:` touching several apps
  releases all of them, so groundwork goes in as `build:` or `refactor:`.
- Merging the release tooling opened one release pull request per app at
  once, each proposing 0.1.0.
- The release script is this repository's own code, with its own tests
  (`mise run //release:test`), and the `release/` directory is its own
  project.
- Which apps are released was first a list
  ([ADR 15](0015-list-released-apps-in-packages-toml.md)), later inferred
  ([ADR 23](0023-every-top-level-directory-in-apps-is-an-app.md)).

## Links

- [docs/CONTRIBUTING.md: Releases](../CONTRIBUTING.md#releases)
- [#52](https://github.com/CallumKerson/monorepo-ci-lab/pull/52): release
  apps through a release pull request with git-cliff
- [#150](https://github.com/CallumKerson/monorepo-ci-lab/pull/150): title
  release pull requests with a `v` and link changelog headings
- [#209](https://github.com/CallumKerson/monorepo-ci-lab/pull/209),
  [#211](https://github.com/CallumKerson/monorepo-ci-lab/pull/211): later
  release fixes
