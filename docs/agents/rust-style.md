# Rust style

Rust here follows the
[Google Rust Style Guide](https://google.github.io/styleguide/rustguide.html),
enforced by the settings of the
[enforcement kit](https://github.com/DaniAkash/Google-Rust-Style-Guide)
([ADR 29](../adr/0029-lint-rust-with-the-google-rust-style-guide-kit.md)).

## Where the rules live

All at the root, shared by every crate:

- Lint levels: `[workspace.lints]` in `Cargo.toml`. Each crate has
  `[lints] workspace = true` and nothing else.
- Clippy settings: `.config/clippy.toml`.
- Formatting: `.config/rustfmt.toml`.
- Banned crates, allowed licences and sources: `.config/deny.toml`.

A new crate inherits `edition`, `license`, `publish` and `lints` from the
workspace, and takes its dependencies from `[workspace.dependencies]`.

## Writing Rust

1. Run `mise run //<crate>:lint`: rustfmt, clippy with `-D warnings`, and
   cargo-deny.
2. When a lint fires, fix the code. If the guide grants an exception,
   suppress it at the narrowest scope with a reason a reviewer can check:
   `#[expect(clippy::exhaustive_structs, reason = "...")]`. Never use
   `#[allow]`, and never edit the files above to silence a warning.
3. For the rules no tool checks (naming, error types, newtypes, iterators
   and the rest), follow the kit's
   [`AGENTS.md`](https://github.com/DaniAkash/Google-Rust-Style-Guide/blob/main/AGENTS.md).

## Reviewing Rust

Follow the kit's
[human review guide](https://github.com/DaniAkash/Google-Rust-Style-Guide/blob/main/docs/human-review.md),
starting with every `#[expect]` and `unsafe`. Also check by hand the
formatting rules stable rustfmt skips:

- One `use` statement per module, with no nested `::` inside braces
  (`imports_granularity = "Module"`).
- Lower-case hex literals (`hex_literal_case`).
- Macro matchers formatted like code (`format_macro_matchers`).

A change to `[workspace.lints]` or the files in `.config/` needs its own
reason in the pull request.
