# Architecture decision records

Each file here records one decision: the context it was made in, what was
decided, and what follows from it. They are numbered in the order the
decisions were made, so read in order they show how the lab evolved.
[`docs/REPORT.md`](../REPORT.md) has the measurements behind most of them.

## Changing a decision

An accepted ADR is not rewritten. To change a decision, write a new ADR
and link the two:

- The new ADR explains what changed and why, and its status says
  `Supersedes ADR N` (or `Amends ADR N`, when part of the old decision
  still stands).
- The old ADR's status becomes `Superseded by ADR M` (or `Amended by
  ADR M`). Nothing else in it changes, so it still says what was decided
  and why at the time.

Typos and broken links can be fixed in place.

## Writing one

Name the file `NNNN-short-title.md`, with the next free number, and use
these sections:

```markdown
# N. Title, stated as the decision

Date: YYYY-MM-DD (when the decision was made)

## Status

Proposed, Accepted, Superseded by ADR M, or Accepted, amended by ADR M.

## Context

The problem, the forces at play and the options considered.

## Decision

What was decided.

## Consequences

What follows, good and bad, including what it rules out.

## Links

Pull requests, issues and report sections behind the decision.
```

## Index

| ADR | Decision | Status |
| --- | --- | --- |
| [1](0001-select-projects-with-mise-affected.md) | Select what CI checks with mise's `--affected` | Accepted |
| [2](0002-three-tiers-of-checks.md) | Three tiers of checks | Accepted, amended by ADRs 28 and 31 |
| [3](0003-prove-every-shortcut-with-a-scenario.md) | Prove every shortcut with a mutation scenario | Accepted, amended by ADR 26 |
| [4](0004-declare-edges-mise-cannot-infer.md) | Declare the edges mise can't infer | Accepted |
| [5](0005-share-the-task-cache-from-main.md) | Share the mise task cache from main only | Accepted, amended by ADR 36 |
| [6](0006-each-language-has-a-toolset-and-task-templates.md) | Each language has a toolset and task templates | Accepted |
| [7](0007-one-ci-job-per-affected-project.md) | One CI job per affected project | Accepted, amended by ADR 40 |
| [8](0008-cache-rust-builds-with-rust-cache.md) | Cache Rust builds with rust-cache on hosted runners | Accepted, amended by ADR 34 |
| [9](0009-one-lint-config-per-language-at-the-root.md) | One lint config per language, at the root | Accepted, amended by ADR 29 |
| [10](0010-a-polyglot-app-is-an-app-group.md) | A polyglot app is an app group | Accepted |
| [11](0011-keep-lint-only-tools-apart.md) | Keep lint-only tools apart from project tools | Accepted |
| [12](0012-ci-ok-is-the-only-required-check.md) | `ci-ok` is the only required check, and fails closed | Accepted |
| [13](0013-files-outside-every-project-select-everything.md) | A file outside every project selects everything, unless ignored | Accepted |
| [14](0014-release-each-app-through-its-own-release-pull-request.md) | Release each app through its own release pull request | Accepted, amended by ADRs 32 and 41 |
| [15](0015-list-released-apps-in-packages-toml.md) | List released apps in `release/packages.toml` | Superseded by ADR 23 |
| [16](0016-a-github-app-makes-releases.md) | A GitHub App makes releases, with its key in a main-only environment | Accepted, amended by ADR 32 |
| [17](0017-pin-every-dependency-and-bump-with-renovate.md) | Pin every dependency exactly, and bump it with Renovate | Accepted, amended by ADR 30 |
| [18](0018-versions-live-in-manifests-and-releases-make-tags.md) | Versions live in manifests, and GitHub releases make the tags | Accepted, amended by ADRs 32 and 41 |
| [19](0019-audit-through-hk-and-report-to-code-scanning.md) | Audit through hk, and report to code scanning without failing CI | Accepted, amended by ADR 34 |
| [20](0020-run-codeql-for-affected-languages.md) | Run CodeQL only for the languages a change affects | Accepted, amended by ADRs 27 and 32 |
| [21](0021-libraries-are-shared-apps-are-not.md) | Libraries are shared, apps are not | Accepted, amended by ADR 39 |
| [22](0022-sign-cli-releases-with-packslip.md) | Sign CLI releases with packslip, so mise can install them | Accepted, amended by ADR 41 |
| [23](0023-every-top-level-directory-in-apps-is-an-app.md) | Every top-level directory in `apps/` is an app | Accepted, amended by ADR 41 |
| [24](0024-shared-tooling-works-by-convention.md) | Shared tooling works by convention, never by knowing a project | Accepted, amended by ADR 25 |
| [25](0025-deploy-released-apps-through-deploy-pull-requests.md) | Deploy released apps through Deploy pull requests | Accepted, amended by ADRs 35, 36, 38 and 41 |
| [26](0026-run-the-scenarios-locally-not-in-ci.md) | Run the scenarios locally, not in CI | Accepted |
| [27](0027-run-codeql-only-for-toolchains-whose-code-changed.md) | Run CodeQL only for toolchains whose code changed | Accepted, amended by ADR 33 |
| [28](0028-scan-for-secrets-before-commit-push-and-in-ci.md) | Scan for secrets before a commit, before a push and in CI | Accepted |
| [29](0029-lint-rust-with-the-google-rust-style-guide-kit.md) | Lint Rust with the Google Rust Style Guide kit | Accepted |
| [30](0030-lock-every-tool-in-one-root-lock-file.md) | Lock every tool in one root lock file | Accepted |
| [31](0031-leave-python-syntax-checks-to-ruff.md) | Leave Python syntax checks to ruff | Accepted |
| [32](0032-release-without-a-merge-queue-and-call-github-through-gh.md) | Release without a merge-queue path, and call GitHub through gh | Accepted, amended by ADR 39 |
| [33](0033-choose-codeql-languages-by-file-extension.md) | Choose CodeQL languages by file extension | Accepted, amended by ADR 40 |
| [34](0034-keep-one-cache-entry-per-key-prefix-on-main.md) | Keep one cache entry per key prefix on main | Accepted, amended by ADR 36 |
| [35](0035-let-fnox-gh-git-and-mise-do-the-deploy-bots-plumbing.md) | Let fnox, gh, git and mise do the deploy bot's plumbing | Accepted |
| [36](0036-cache-tasks-per-project-and-preview-only-changed-deployments.md) | Cache tasks per project, and preview only when a Deployment changes | Accepted, amended by ADR 37 |
| [37](0037-the-deploy-bot-plans-each-deployment-stage.md) | The deploy bot plans each Deployment stage | Accepted |
| [38](0038-a-passing-stage-closes-the-failure-issues-it-fixes.md) | A passing stage closes the failure issues it fixes | Accepted |
| [39](0039-the-release-and-deploy-tooling-share-a-conventions-library.md) | The release and deploy tooling share a conventions library | Superseded by ADR 41 |
| [40](0040-plan-ci-with-the-affected-action.md) | Plan CI with the affected action | Accepted |
| [41](0041-release-with-the-release-actions.md) | Release with the release actions, and publish only complete releases | Accepted |
