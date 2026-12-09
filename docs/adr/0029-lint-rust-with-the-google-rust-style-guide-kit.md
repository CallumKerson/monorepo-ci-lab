# 29. Lint Rust with the Google Rust Style Guide kit

Date: 2026-12-09

## Status

Accepted. Amends [ADR 9](0009-one-lint-config-per-language-at-the-root.md).

## Context

The Rust crates shared only `.config/rustfmt.toml`. Clippy ran with its
defaults, there was no `[workspace.lints]`, and nothing checked the
licences or sources of dependencies, or banned any crate (#206). The
[Google Rust Style Guide enforcement kit](https://github.com/DaniAkash/Google-Rust-Style-Guide)
turns the guide's mechanical rules into rustfmt, clippy and cargo-deny
settings, and lists the rules that only review can check.

## Decision

The kit's settings are the single Rust lint config, all at the root:

| Setting | Where |
| --- | --- |
| rustc, rustdoc and clippy lint levels | `[workspace.lints]` in the root `Cargo.toml` |
| Clippy settings | `.config/clippy.toml`, found through `CLIPPY_CONF_DIR` |
| Formatting | `.config/rustfmt.toml`, through `RUSTFMT_CONFIG` |
| Banned crates, licences, sources | `.config/deny.toml`, which cargo-deny finds itself |

- Every crate sets `[lints] workspace = true` and inherits `edition`,
  `license` and `publish` from `[workspace.package]`. No crate sets its
  own lint levels or tool config. Apps keep their own `version`, which
  their releases write ([ADR 18](0018-versions-live-in-manifests-and-releases-make-tags.md)).
- `rs:lint` runs `cargo deny check bans licenses sources` after clippy,
  from the crate's directory, so it checks only that crate's dependencies
  and is cached and selected with the crate. cargo-deny is in
  `toolsets/rust.toml`.
- cargo-deny's advisory check stays off. osv-scanner already reports Rust
  advisories in the hk audit hook
  ([ADR 19](0019-audit-through-hk-and-report-to-code-scanning.md)), and
  advisories change without a commit, so a cached lint task would hide
  new ones.
- A lint that fires is fixed in the code. Where the guide allows an
  exception, the code uses `#[expect(..., reason = "...")]` at the
  narrowest scope. The config is never loosened to silence a warning.
- The repository stays on stable Rust. Stable rustfmt warns about and
  skips the kit's three nightly-only options (`hex_literal_case`,
  `format_macro_matchers`, `imports_granularity`), which stay in the file
  as the rules review checks instead.

## Consequences

- A change to any of these files reruns every Rust project's lint and
  test, like any shared language config.
- Public items need docs, `#[must_use]` where clippy suggests it, and
  `#[non_exhaustive]` on public types, apps included.
- A dependency with a new licence or from outside crates.io fails lint
  until `deny.toml` allows it, in a reviewed change.
- Agents and reviewers follow `docs/agents/rust-style.md`.

## Links

- [#206](https://github.com/CallumKerson/monorepo-ci-lab/issues/206):
  share one Rust lint config
