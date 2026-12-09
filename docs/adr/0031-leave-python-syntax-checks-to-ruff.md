# 31. Leave Python syntax checks to ruff

Date: 2026-12-09

## Status

Accepted. Amends [ADR 2](0002-three-tiers-of-checks.md).

## Context

Tier 1 installs no language toolchain ([ADR 2](0002-three-tiers-of-checks.md)),
but hk's `python_check_ast` step parsed Python files with whatever
`python3` came first on `PATH`. The `lint` task gets no Python from mise,
so in CI that was the runner image's Python, and locally whatever was
installed. The Python projects use the Python in `toolsets/python.toml`,
so syntax newer than the machine's Python, such as unbracketed
`except A, B:` from 3.14, would pass locally and fail in CI, or the other
way round. Pull requests lint only changed files, so it would surface on
the first full lint after such a change.

Two fixes were considered:

- Give the `lint` task the toolset's Python, and keep the two versions in
  step with Renovate or a check. That puts a language toolchain in tier 1
  and adds a version to keep in sync.
- Drop `python_check_ast`. It is the only tier-1 step that needs a Python
  (`python_debug_statements` runs `hk util`), and ruff already reports
  syntax errors: they can't be deselected (the E999 rule was removed in
  ruff 0.8). ruff
  checks syntax against `target-version` in the root `pyproject.toml`, not
  the installed Python: `except A, B:` fails under `py313` and passes under
  `py314`.

## Decision

Remove `python_check_ast` from hk's tier-1 steps and leave Python syntax
checks to ruff, against `target-version` (`py314`). ty still checks each
Python project in tier 2.

## Consequences

- Tier 1 needs no Python, and its result no longer depends on the
  machine's Python.
- `target-version` has to keep up with the projects' `requires-python`
  floor (`>=3.14`), the oldest Python they must run on, not with the
  newer Python in `toolsets/python.toml`. So ruff flags 3.15-only syntax,
  as intended.
- A `target-version` that is too low fails safe: ruff flags newer syntax
  that the projects' Python could parse, so the mistake shows up as a lint
  failure rather than a wrong pass.

## Links

- [#205](https://github.com/CallumKerson/monorepo-ci-lab/issues/205): run
  hk's `python_check_ast` with the toolset's Python
