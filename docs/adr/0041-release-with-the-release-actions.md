# 41. Release with the release actions, and publish only complete releases

Date: 2026-12-25

## Status

Accepted. Supersedes
[ADR 39](0039-the-release-and-deploy-tooling-share-a-conventions-library.md).
Amends [ADR 14](0014-release-each-app-through-its-own-release-pull-request.md),
[ADR 18](0018-versions-live-in-manifests-and-releases-make-tags.md),
[ADR 22](0022-sign-cli-releases-with-packslip.md),
[ADR 23](0023-every-top-level-directory-in-apps-is-an-app.md) and
[ADR 25](0025-deploy-released-apps-through-deploy-pull-requests.md).

## Context

CallumKerson/mise-monorepo-actions, which already plans CI
([ADR 40](0040-plan-ci-with-the-affected-action.md)), now has release
actions that do what `release/release.py` did: find the apps to release from
mise's project graph, write their changelogs and versions with git-cliff,
open signed release pull requests and make the releases.

`release.py` also published a release before its files were built. A failed
build left a public release with files missing, and a CLI could be
installed before its packslip was attached.

## Decision

- **The release workflow runs the release actions**, pinned to a commit.
  `release/reconcile` tags and drafts merged releases, `release/plan` lists
  the apps to release, `release/propose` opens each one's release pull
  request and `release/publish` publishes a draft. `release.py` goes.
- **An app opts in to releases with two tasks**, `next-version` and
  `prepare-release`, which extend templates in the root `.config/mise.toml`.
  They run the actions' default tasks and git-cliff config, from the same
  release as the workflow's pins. An app group's `prepare-release` also
  depends on a `version-components` task, which writes the version into
  every component's manifest. Every directory in `apps/` is still an app.
- **`VERSION` replaces `.release-version`**, as the default tasks write it.
- **A release stays a draft until it has all its files.**
  `release-package.yaml` runs once per draft: it builds and attaches the
  files, signs and attaches the binaries' packslip, then publishes. The
  jobs of one app hold back only that app.
- **Publishing a release opens its Deploy pull request**, through
  `open-deploy.yaml`, rather than a job of the release workflow. A
  `release: published` run is on the release's tag, and only `main` may use
  the `release` environment, so the workflow starts itself again on `main`
  to use the release app's key.
- **`libs/release-conventions` goes.** With one tool left to read them, the
  conventions move into `deploy/`.

## Consequences

- The lab no longer maintains or tests its own release tool. A change to
  how releases work is a change to the actions repository, then a release of
  it.
- An app in `apps/` without the two tasks is never released.
- An app releases one version at a time: while its draft is unpublished, it
  gets no new release pull request.
- A tag now exists before its release is public. Nothing here runs on tags.
- Changelog headings are the linked tag, without the date, and entries link
  their pull request instead of naming the commit. The deploy bot reads
  both forms.
- packslips are now signed by `release-package.yaml`, not `release.yaml`.
  mise pins a tool's signing workflow, so it refuses to update a CLI
  installed from an earlier release until `mise packslip forget` is run for
  it, or its config lists both workflows.

## Links

- [docs/CONTRIBUTING.md: Releases](../CONTRIBUTING.md#releases)
- [#335](https://github.com/CallumKerson/monorepo-ci-lab/issues/335):
  release with the release actions
- [#305](https://github.com/CallumKerson/monorepo-ci-lab/issues/305): keep
  a release a draft until its files are attached
