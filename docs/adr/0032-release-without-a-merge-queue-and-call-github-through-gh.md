# 32. Release without a merge-queue path, and call GitHub through gh

Date: 2026-12-10

## Status

Accepted. Amends [ADR 14](0014-release-each-app-through-its-own-release-pull-request.md),
[ADR 16](0016-a-github-app-makes-releases.md),
[ADR 18](0018-versions-live-in-manifests-and-releases-make-tags.md) and
[ADR 20](0020-run-codeql-for-affected-languages.md). Amended by
[ADR 39](0039-the-release-and-deploy-tooling-share-a-conventions-library.md).

## Context

`release/release.py` had grown to 517 lines, about a fifth of it code no
run could reach or code that reimplemented a tool:

- **A merge-queue path.** ADR 14 had a queued release pull request left
  alone, and CI's `release` job fail a merge group whose release pull
  request missed a change merged ahead of it. ADR 16 had a dequeued release
  pull request start a release run on `main`, and ADR 20 kept CodeQL out
  of merge groups. But `main`'s ruleset has no merge queue, and CI never
  had a `merge_group` run, so none of it ever ran outside its unit tests.
- **Legacy tag forms.** ADR 18 kept the first releases' `<app>-0.1.0`
  tags working, so git-cliff, `publish` and the deploy tooling accepted
  both tag forms. Every app's latest release now has a `<app>-v<version>`
  tag.
- **GitHub by hand.** #102 replaced `gh` with a urllib wrapper for REST
  and GraphQL, and parsed the `origin` remote for the repository, after
  CI's `CLICOLOR_FORCE` broke parsing `gh`'s output (#85). `gh` turns
  colour off with `NO_COLOR`, and tests can put a fake `gh` on `PATH`.

Keeping the merge-queue path as commented-out code was considered, but no
lint or test would check it.

## Decision

- Remove the merge-queue path: `release.py check`, `plan --skip-queued`,
  CI's `merge_group` trigger, `release` job and CodeQL's merge-group skip,
  and the release workflow's `dequeued` trigger and `refresh` job.
  [Releasing through a merge queue](../merge-queues.md) explains what each
  piece did, with permalinks to the tested code, and how to add it back.
- Accept only `<app>-v<version>` tags, release titles and changelog
  headings.
- Call GitHub through `gh`, with `NO_COLOR` set, from one `gh()` helper in
  `release.py` that the deploy tooling uses too. Tests put a fake `gh` on
  `PATH` that records each call and answers from fixtures.
- Declare each release command's arguments once, in its mise task's
  `usage`.

## Consequences

- `release.py` is under 350 lines, and its tests cover only code that
  runs.
- A change can still land on `main` between the release workflow's last
  refresh of a release pull request and its merge, and ship in that
  release without being in its changelog. Requiring branches to be up to
  date before merging would close that window; a merge queue widens it, so
  adding one means adding the path back first, from
  [Releasing through a merge queue](../merge-queues.md).
- A release pinned or changelog section written with the old `<app>-0.1.0`
  form isn't recognised any more. No current pin uses one.
- The release job installs `gh` through mise, pinned like every other
  tool.

## Links

- [docs/merge-queues.md](../merge-queues.md)
- [#85](https://github.com/CallumKerson/monorepo-ci-lab/pull/85),
  [#102](https://github.com/CallumKerson/monorepo-ci-lab/pull/102): `gh`
  output parsing under `CLICOLOR_FORCE`, and the move to urllib
- [#121](https://github.com/CallumKerson/monorepo-ci-lab/pull/121): tag
  releases `<name>-v<version>`
- [#277](https://github.com/CallumKerson/monorepo-ci-lab/issues/277): remove
  dead paths and call GitHub through gh
