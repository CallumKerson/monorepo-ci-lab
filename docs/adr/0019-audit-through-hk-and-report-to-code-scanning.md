# 19. Audit through hk, and report to code scanning without failing CI

Date: 2026-12-03

## Status

Accepted, amended by
[ADR 34](0034-keep-one-cache-entry-per-key-prefix-on-main.md).

## Context

The repository needs to know about vulnerable dependencies, risky
workflows and vulnerable tools, and GitHub code scanning can track alerts
on `main` and show new ones on pull requests from SARIF reports. Each
ecosystem has its own auditor (uv audit, cargo-audit, govulncheck), but
running four tools, some needing their toolchains, costs time and setup.

An advisory can be published with no code change, so a failing audit
would block unrelated pull requests.

## Decision

Three audits, each a `//scripts:audit-<name>` task that runs one step of
hk's `audit` hook and writes a SARIF report, uploaded under its own code
scanning category:

| Category | Scanner |
| --- | --- |
| `dependencies` | osv-scanner (hk's builtin), over every lockfile and `go.mod` |
| `actions` | jactionlint with its online checks, `--online=strict` |
| `tools` | `mise audit --monorepo`, over every project's mise tools |

- They run in their own workflow, `audit.yaml`, on pull requests, pushes
  to `main` and daily, so each category has one analysis.
- Findings don't fail the jobs, and the audits aren't part of `ci-ok`.
  A scanner that fails without a report does fail its job.
- Each task is cached on the files its scanner reads. Pull requests run
  read-only, so one that changes none of them restores `main`'s report.

## Consequences

- One scanner reads every lockfile in seconds with no toolchain.
  It gives up govulncheck's reachability: a Go finding means a module
  requires a vulnerable version, not that it calls the vulnerable code.
- Dependency findings sit at line 1 of their lockfile, so code scanning
  doesn't comment on the line a pull request changed. A script that found
  the pinning line was dropped for a simpler setup (#198): lockfiles
  change through package managers and Renovate, rarely by hand.
- Most dependency findings repeat Dependabot alerts. What code scanning
  adds is jactionlint's workflow checks and results per pull request.
- It needs hk 2.16.0 or later and mise 2026.12.3 or later, which shipped
  the SARIF fixes the lab asked for (#174).

## Links

- [REPORT.md: Security audits](../REPORT.md#security-audits)
- [#153](https://github.com/CallumKerson/monorepo-ci-lab/pull/153): audit
  dependencies and workflows, reported to code scanning
- [#157](https://github.com/CallumKerson/monorepo-ci-lab/pull/157): audit
  the tools each project pins
- [#168](https://github.com/CallumKerson/monorepo-ci-lab/pull/168): run
  the audits as a workflow of their own
- [#198](https://github.com/CallumKerson/monorepo-ci-lab/pull/198): run
  every audit through hk
