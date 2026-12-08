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
| [2](0002-three-tiers-of-checks.md) | Three tiers of checks | Accepted |
| [3](0003-prove-every-shortcut-with-a-scenario.md) | Prove every shortcut with a mutation scenario | Accepted |
| [4](0004-declare-edges-mise-cannot-infer.md) | Declare the edges mise can't infer | Accepted |
| [5](0005-share-the-task-cache-from-main.md) | Share the mise task cache from main only | Accepted |
| [6](0006-each-language-has-a-toolset-and-task-templates.md) | Each language has a toolset and task templates | Accepted |
| [7](0007-one-ci-job-per-affected-project.md) | One CI job per affected project | Accepted |
| [8](0008-cache-rust-builds-with-rust-cache.md) | Cache Rust builds with rust-cache on hosted runners | Accepted |
| [9](0009-one-lint-config-per-language-at-the-root.md) | One lint config per language, at the root | Accepted |
| [10](0010-a-polyglot-app-is-an-app-group.md) | A polyglot app is an app group | Accepted |
| [11](0011-keep-lint-only-tools-apart.md) | Keep lint-only tools apart from project tools | Accepted |
| [12](0012-ci-ok-is-the-only-required-check.md) | `ci-ok` is the only required check, and fails closed | Accepted |
| [13](0013-files-outside-every-project-select-everything.md) | A file outside every project selects everything, unless ignored | Accepted |
