# 38. A passing stage closes the failure issues it fixes

Date: 2026-12-11

## Status

Accepted. Amends
[ADR 25](0025-deploy-released-apps-through-deploy-pull-requests.md).

## Context

ADR 25 has a failed deploy, smoke check, promotion or drift check open an
issue, or comment on the open one, and fixes it forward. Nothing closed
those issues. Once the cause was fixed, or turned out to be temporary,
the issue stayed open until someone closed it by hand. #287 stayed open
after both of its fixes had shipped, and a drift check run two minutes
after a deploy failed once on Cloudflare read lag, then passed minutes
later.

## Decision

- **A pass closes the issues it fixes.** A new `resolve` job in
  `deployment.yaml` runs when the stage succeeds, and
  `//deploy:resolve <stage> <app> <environment>` closes the Deployment's
  open failure issues, each with a comment linking the passing run.
- **A passing deploy** (deployed, smoke-checked and promoted) closes the
  Deployment's deploy, smoke and promote issues. **A passing drift check**
  closes its drift issue. A preview closes nothing.
- **For any version.** Deploy, smoke and promote issue titles name the
  version, but a newer version deploying cleanly supersedes a failed one,
  as deploys fix forward. `resolve` matches each title template from
  `ISSUES` with the version as a wildcard.
- **One pass is enough.** Drift checks run once a day, and a later failure
  opens a new issue rather than reopening the closed one, so each incident
  keeps its own history.
- `stage_plan` decides it with a `resolve` flag, as ADR 37 has it decide
  every other job.

## Consequences

- Open failure issues are the ones still failing.
- One passing drift check after a flaky failure closes its issue, even if
  the next one fails again; that failure opens a fresh issue.
- The `resolve` job holds `issues: write`, which the callers of
  `deployment.yaml` already grant.

## Links

- Issue #308. #287 is the issue that had to be closed by hand.
