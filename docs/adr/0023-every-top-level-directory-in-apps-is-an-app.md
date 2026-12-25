# 23. Every top-level directory in `apps/` is an app

Date: 2026-12-08

## Status

Accepted. Supersedes [ADR 15](0015-list-released-apps-in-packages-toml.md).
Amended by [ADR 41](0041-release-with-the-release-actions.md).
`infra/pulumi-py`, which it describes, was removed in
[#230](https://github.com/CallumKerson/monorepo-ci-lab/issues/230).

## Context

[ADR 15](0015-list-released-apps-in-packages-toml.md) listed the released
apps in `release/packages.toml`, so each new app had to be registered by
hand, and the list could drift from `apps/`. Meanwhile the layout already
says what an app is: `apps/` holds the apps,
[ADR 21](0021-libraries-are-shared-apps-are-not.md) keeps them from
depending on each other, and an app group is a single directory there
([ADR 10](0010-a-polyglot-app-is-an-app-group.md)).

## Decision

Every top-level directory in `apps/` is an app, named after its
directory, and gets its own release pull request. There is no opt-out,
and `release/packages.toml` goes.

- An app group is one app, released as a whole. Its components are not
  apps of their own.
- Versions stay where [ADR 18](0018-versions-live-in-manifests-and-releases-make-tags.md)
  puts them: the manifest when the app root has one, `.release-version`
  otherwise. An app group's `.release-version` is its version, and each
  release writes it into every component's manifest too, so the
  components can't drift from the app.
- Nothing outside `apps/` is released. `infra/pulumi-py`, released
  under ADR 15, stops at `pulumi-py-v0.2.0` until
  [#217](https://github.com/CallumKerson/monorepo-ci-lab/issues/217)
  decides how `infra/` is released and deployed.

## Consequences

- Adding a directory to `apps/` is enough to release it, and nothing in
  `apps/` can go unreleased by mistake.
- Code that shouldn't be released doesn't belong in `apps/`.
- The release tooling and its tests change to find apps from the
  directory layout.
- `infra/pulumi-py` gets no release pull requests in the meantime, though
  its changes still run CI.

## Links

- [#208](https://github.com/CallumKerson/monorepo-ci-lab/issues/208):
  release every top-level directory in `apps/` as an app
- [#217](https://github.com/CallumKerson/monorepo-ci-lab/issues/217):
  decide how `infra/` is released and deployed
