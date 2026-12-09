# 26. Run the scenarios locally, not in CI

Date: 2026-12-09

## Status

Accepted. Amends [ADR 3](0003-prove-every-shortcut-with-a-scenario.md).

## Context

ADR 3 ran every scenario as its own job on every pull request and push to
`main`, through the Scenarios workflow. With 32 scenarios, each a cold run
in a fresh clone, that is the largest share of the repository's Actions
jobs. When several pull requests push at once, as a stack does, the
scenario jobs queue ahead of `ci.yaml` and `ci-ok` waits for runners.

The Scenarios workflow was never a required check (ADR 12), so a failure
there didn't block a merge either: it only slowed the checks that do.

## Decision

Remove the Scenarios workflow. The scenarios stay in
`scripts/scenarios.py` and are run locally: the scenarios a change affects
before pushing it, as `AGENTS.md` and `docs/CONTRIBUTING.md` describe, and
the whole set before a change to selection, caching or the planner merges.

Everything else in ADR 3 stands: every shortcut still needs a scenario that
proves it.

## Consequences

- Pull requests run only `ci.yaml`, the audit and CodeQL, so `ci-ok`
  reports sooner.
- Nothing runs the scenarios automatically any more. A change that breaks
  one, such as a tool bump a scenario pins, is only caught when someone
  runs it.
- Renovate's tool bumps no longer exercise the scenarios.
