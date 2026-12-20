# Releasing through a merge queue

This repository merges pull requests without a merge queue, so its release
tooling has no merge-queue path. It had one until
[ADR 32](adr/0032-release-without-a-merge-queue-and-call-github-through-gh.md)
removed it. This page explains what that path did, so a repository that
uses a queue can add it back. Every link below points at the code at
commit `4a5c25a`, a commit that has it, where it was tested, so copy
from there rather than from a sketch.

The path was never exercised by a real queue here: `main`'s ruleset never
had one, and CI never had a `merge_group` run. Only its unit tests ran.

## The problem

A release pull request lists the changes in its changelog section when it
is prepared. In a merge queue, it may be queued behind other pull requests
that touch the same app. The queue builds it on top of them, so the merged
release pull request would ship their changes without listing them in its
changelog or in the GitHub release's notes.

Without a queue the window is short, but it exists. The release workflow
rewrites each release pull request on every push to `main`, but `main`'s
ruleset doesn't require a branch to be up to date before it merges. So a
change can land on `main` and the release pull request be merged before
the workflow refreshes it, shipping the change without listing it. A queue
widens that window to everything queued ahead, which is why the check
below existed. Requiring branches to be up to date before merging closes
the race without a queue, at the cost of updating every pull request
behind `main` before it merges.

## What each piece did

- **CI's `merge_group` trigger and base.** `ci.yaml` ran on
  [`merge_group`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L18),
  and the plan job took the
  [group's base commit](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L89-L96)
  (`github.event.merge_group.base_sha`) as the base for `--affected`.
  CodeQL
  [skipped merge groups](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L229).
- **The `release` check job.** In a merge group only, the
  [`release` job](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L206-L224)
  ran `mise run //release:check <base>`, which failed the group if a
  release pull request in it missed a change merged ahead of it.
- **Its `ci-ok` branch.** `ci-ok`
  [needed `release`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L281)
  and
  [required it to pass in a merge group](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/ci.yaml#L299-L313),
  and to be skipped otherwise.
- **`release.py check`.** The
  [`check` task](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/.config/mise.toml#L21-L23)
  ran the
  [`check` command](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L507-L511),
  which calls
  [`stale_releases()` and its helpers](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L431-L474).
  For each app whose recorded version changed since the base, it checks
  out the app's release commit, asks git-cliff for the unreleased commits
  there and fails if the changelog's latest section misses any. It reads
  the version at the base with the `rev` argument of
  [`recorded_version()`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L120-L129)
  and
  [`released_versions()`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L164-L167),
  which went with it.
  [Its tests](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/tests/test_release.py#L314-L353)
  cover a current release, a change merged ahead of the release and one
  queued behind it.
- **`plan --skip-queued`.** Pushing to a queued pull request's branch takes
  it out of the queue, so the release workflow's
  [plan step](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/release.yaml#L88-L92)
  left queued release pull requests alone:
  [`plan --skip-queued`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L494-L501)
  dropped the apps whose `release/<app>` branch
  [`queued_branches()`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L397-L407)
  found in the queue, through GraphQL's `isInMergeQueue`. Changes after
  it went into the app's next release pull request.
- **release.yaml's `dequeued` refresh.** When the queue dropped a release
  pull request, for a failed `release` check or anything else, the release
  workflow ran on
  [`pull_request` `dequeued`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/release.yaml#L19-L20).
  The `release` environment refuses a pull request's merge ref, so its
  [`refresh` job](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/release.yaml#L36-L49)
  only started a release run on `main` with `workflow_dispatch`, which
  rewrote the pull request. The
  [concurrency group](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/release.yaml#L25-L28)
  kept these runs out of the one-at-a-time `release` group, and the
  [plan job](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/.github/workflows/release.yaml#L52)
  skipped them.
- **Publishing at the release commit.** This one stays:
  [`releases()`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L300-L319)
  targets the commit whose title is the release pull request's, from
  [`release_commit()`](https://github.com/CallumKerson/monorepo-ci-lab/blob/4a5c25a300a57a1a8d7ddae33c6fc959436c3cb0/release/release.py#L281-L285),
  not `HEAD`. Later pull requests in the same merge group then stay out of
  the release.

## Turning it on

1. Add a merge queue to `main`'s ruleset, with `ci-ok` as its required
   check.
2. In `ci.yaml`, add the `merge_group` trigger, the `release` job,
   `release` in `ci-ok`'s `needs` and its branch in `ci-ok`'s check.
   Pass the group's `base_sha` to the `affected` action's `base` input
   for `merge_group` events, and check that it selects the group's tests.
   Decide whether CodeQL runs in merge groups. The action's event
   file and language outputs use a full run for events it does not
   recognise, even when `base` limits test selection.
3. In `release/`, add back `check`, `plan --skip-queued` and the functions
   they use, with their tests, and the `check` task in
   `release/.config/mise.toml`. `release.py` now calls GitHub through
   `gh()`, so port `queued_branches()` to `gh api graphql`, and give
   `recorded_version()` back its `rev` argument.
4. In `release.yaml`, add the `pull_request` `dequeued` trigger, the
   `refresh` job, the concurrency group's special case and the plan job's
   `if`, and pass `--skip-queued` to the plan step, with `GH_TOKEN`.
5. Rerun the checks above in a scratch repository with a queue before
   relying on them: they have never run against a real one.
