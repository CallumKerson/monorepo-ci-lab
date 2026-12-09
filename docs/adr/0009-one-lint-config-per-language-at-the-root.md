# 9. One lint config per language, at the root

Date: 2026-11-24

## Status

Accepted, amended by [ADR 29](0029-lint-rust-with-the-google-rust-style-guide-kit.md).

## Context

Each linter and formatter could have a config per project, or one for the
repository. Per-project configs let projects drift apart, and each copy is
one more file to keep current. Tool configs were also spread across the
root next to the workspace manifests.

## Decision

Each language's linters and formatters have one config, shared by every
project in that language, kept in `.config/` with the root mise config
and `hk.pkl`:

| Language | Config |
| --- | --- |
| Python | `[tool.ruff]` in the root `pyproject.toml` |
| TypeScript | `.config/oxlintrc.json`, and `tsconfig.base.json`, which every project extends |
| Go | `.config/golangci.yaml` |
| Rust | `.config/rustfmt.toml`, `.config/nextest.toml` |
| Every file | `.config/typos.toml`, `rumdl.toml`, `ryl.toml`, `tombi.toml` |

Each project's own config lives in `<project>/.config/mise.toml`. Tools
that don't look in `.config/` on their own are pointed at it: the root
config sets `GOLANGCI_CONFIG`, `OXLINT_CONFIG` and `RUSTFMT_CONFIG`, which
the task templates pass on, and `hk.pkl` passes `--config` to typos and
oxlint.

## Consequences

- Every project in a language is held to the same rules, and a rule
  changes in one place.
- A change to a config that project tasks read reruns every project in
  that language. A change to a config only hk reads selects nothing
  ([ADR 11](0011-keep-lint-only-tools-apart.md)), and tier 1 then checks
  every file.
- Editor integrations for golangci-lint, oxlint, rustfmt and typos need
  the same settings to find their configs.
- Shared clippy, `[workspace.lints]` and cargo-deny settings for Rust
  follow the same rule (#206).

## Links

- [#38](https://github.com/CallumKerson/monorepo-ci-lab/pull/38): move
  tool config into `.config`
- [#206](https://github.com/CallumKerson/monorepo-ci-lab/issues/206):
  share one Rust lint config
