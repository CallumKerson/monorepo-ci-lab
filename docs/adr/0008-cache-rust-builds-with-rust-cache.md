# 8. Cache Rust builds with rust-cache on hosted runners

Date: 2026-11-24

## Status

Accepted, amended by
[ADR 34](0034-keep-one-cache-entry-per-key-prefix-on-main.md).

## Context

Rust is where build caches pay most: cold Rust runs took 5.4–7.1 s
locally against 2.1–2.6 s warm. Two caches were candidates:

- **Swatinem/rust-cache**, which saves and restores `target/` and cargo's
  registry through `actions/cache`.
- **mr-boxington (mbx)**, a content-addressed rustc cache. Locally, from a
  store on disk, it built from an empty `target/` in 0.23 s against
  2.75 s.

On GitHub, with the task cache off so every Rust check compiled, warm
rust-cache jobs took 27 s and warm mbx jobs 35 s. With its `github`
backend, mbx moves the `target/` tree much as rust-cache does, so its
local advantage doesn't carry over.

The toolchain itself also cost time. rustup keeps toolchains outside
mise's data directory, so each Rust job spent about 9 s installing one.

## Decision

- Rust jobs use rust-cache, keyed per project and saved only on `main`.
- Main's Rust job runs with the task cache `write-only`, so cargo builds
  even when a cached result exists, and rust-cache saves a real `target/`.
- The toolchain is cached with mise's other tools (`MISE_RUSTUP_HOME`),
  installed with the `minimal` profile plus clippy and rustfmt.
- mbx stays the choice for self-hosted runners with a persistent `local`
  store or a `remote` one, where nothing moves per job.

## Consequences

- Warm Rust jobs take 16–21 s.
- The minimal profile drops `rust-docs`, about 900 MB of offline HTML, so
  `rustup doc` isn't available. Restoring the toolchain dropped from 11 s
  to 6 s.
- cargo-hakari would compile shared crates once rather than once per
  feature set, but at this size the wall time was the same. Adopt it when
  the Rust workspace grows.
- The mbx experiment was removed (#19). Its results stay in
  `docs/results/`.

## Links

- [REPORT.md: Comparisons](../REPORT.md#comparisons) and
  [Self-hosted runners](../REPORT.md#self-hosted-runners-with-persistent-disks)
- [#13](https://github.com/CallumKerson/monorepo-ci-lab/pull/13): compile
  Rust on `main` so the build cache isn't saved empty
- [#15](https://github.com/CallumKerson/monorepo-ci-lab/pull/15): the
  GitHub mbx and rust-cache comparison
- [#19](https://github.com/CallumKerson/monorepo-ci-lab/pull/19): drop the
  mbx experiment
- [#25](https://github.com/CallumKerson/monorepo-ci-lab/pull/25),
  [#28](https://github.com/CallumKerson/monorepo-ci-lab/pull/28): cache the
  toolchain with the minimal profile
