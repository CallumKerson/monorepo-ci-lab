# 22. Sign CLI releases with packslip, so mise can install them

Date: 2026-12-03

## Status

Accepted, amended by [ADR 41](0041-release-with-the-release-actions.md).

## Context

The CLI apps (go-cli, rs-cli, rs-tool) are released, but a release had no
binaries, so using one meant building it. mise can install a tool from a
GitHub release and verify it, through its `packslip:` backend, when the
release carries a packslip bundle signed with Sigstore.

## Decision

- A CLI has a `binary` task (`extends = "go:binary"` or `"rs:binary"`)
  that cross-compiles on Linux for Linux x64 and macOS arm64 into its
  `dist/` directory. Go cross-compiles on its own; Rust links with zig
  through cargo-zigbuild, a tool of that task only.
- When a CLI's release is published, the release workflow builds it at
  the release's tag, uploads the binaries, and a separate job, which
  can't change the release, signs them keylessly with packslip and
  attaches `packslip.<name>.sigstore.json`.

## Consequences

- `mise use packslip:github.com/CallumKerson/monorepo-ci-lab/go-cli`
  installs a CLI and verifies its signature.
- No macOS runner is needed.
- Keyless signing records each release in Sigstore's public log, which
  suits a public repository.
- A crate that links a C library may not cross-compile this way.
- The repository's allowed actions must include `jdx/packslip`.

## Links

- [docs/CONTRIBUTING.md: Releases](../CONTRIBUTING.md#releases)
- [#169](https://github.com/CallumKerson/monorepo-ci-lab/pull/169): sign
  CLI releases with packslip for mise
