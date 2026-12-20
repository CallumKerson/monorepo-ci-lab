# 40. Plan CI with the affected action

Date: 2026-12-20

## Status

Accepted. Amends [ADR 7](0007-one-ci-job-per-affected-project.md) and
[ADR 33](0033-choose-codeql-languages-by-file-extension.md).

## Context

The lab's Python planner selected tests through mise, built the matrix,
and classified changed files for CodeQL. The shared `affected` action
provides the same project selection and job matrix, as well as event
outputs that the lab can use for its own policies.

## Decision

- Pin the `affected` action to a release commit. Let it select `test`
  gates, enforce coverage and supply the job matrix with its project keys
  and ecosystems.
- Use the action's language detection for CodeQL. The lab builds the
  matrix from those languages and keeps Go on `autobuild`. Run a preview
  only when the action reports a changed Deployment pin on a pull request.
- Keep the lab's task cache mode in the test job. Pull requests read the
  cache, while save runs write it. Rust save runs use write-only mode so
  the build cache is populated.

## Consequences

- The old planner, its task and its selection tests can be removed.
  The local scenario harness still checks mise selection and cache behaviour.
- Language classification follows the pinned action. For example, an HTML
  edit now selects JavaScript and TypeScript analysis.

## Links

- [Issue #334](https://github.com/CallumKerson/monorepo-ci-lab/issues/334)
