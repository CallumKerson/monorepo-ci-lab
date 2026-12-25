# 18. Versions live in manifests, and GitHub releases make the tags

Date: 2026-12-01

## Status

Accepted, amended by [ADR 32](0032-release-without-a-merge-queue-and-call-github-through-gh.md)
and [ADR 41](0041-release-with-the-release-actions.md).

## Context

The first release tooling recorded every app's version in a
`.release-version` file, even when its manifest already had a version
field, and released by pushing a tag from the workflow, with no GitHub
release. An app couldn't report its own version, the manifest's version
went stale, and a run that failed after tagging left the release half
done.

## Decision

- An app's version is its manifest's own field: `version` in
  `pyproject.toml`'s `[project]`, `Cargo.toml`'s `[package]` (not
  `version.workspace`) or `package.json`. The release pull request also
  updates the app's entry in `uv.lock` or `Cargo.lock`. Apps with no such
  field (Go modules, app groups) keep `.release-version`.
- `release.py publish` creates a GitHub release through the API for every
  merged release that has none, at the commit its release pull request
  merged as. GitHub creates the tag; nothing is pushed.
- Releases are titled `<app> v<version>` and tagged `<app>-v<version>`.
  The notes are the app's changelog section.
- An app with a task that writes to `dist/` gets those files attached to
  each release.

## Consequences

- Locked installs keep working after a release, and apps can read their
  own version.
- `publish` checks every current version, so a run that failed part-way
  is finished by the next.
- A Rust crate released on its own needs its own version, not the
  workspace's.
- The first releases kept their `<app>-0.1.0` tags; git-cliff and
  `publish` accept both forms.

## Links

- [docs/CONTRIBUTING.md: Releases](../CONTRIBUTING.md#releases)
- [#101](https://github.com/CallumKerson/monorepo-ci-lab/pull/101): give
  released crates their own versions
- [#102](https://github.com/CallumKerson/monorepo-ci-lab/pull/102): record
  release versions in manifests and create GitHub releases
- [#121](https://github.com/CallumKerson/monorepo-ci-lab/pull/121): tag
  releases `<name>-v<version>`
- [#125](https://github.com/CallumKerson/monorepo-ci-lab/pull/125): attach
  build artefacts to releases
