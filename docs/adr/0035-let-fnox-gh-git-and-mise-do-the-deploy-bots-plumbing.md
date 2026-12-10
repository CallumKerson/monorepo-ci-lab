# 35. Let fnox, gh, git and mise do the deploy bot's plumbing

Date: 2026-12-10

## Status

Accepted. Amends [ADR 25](0025-deploy-released-apps-through-deploy-pull-requests.md).

## Context

`deploy/deploy.py` was 1,414 lines, and much of it did by hand what tools
the lab already uses do:

- `run` exported a profile's secrets with `fnox export`, set them in the
  task's environment itself, and masked each value in the task's output
  with `***`. `fnox exec --redact` sets the secrets, drops `FNOX_AGE_KEY`
  from the task's environment and redacts every value in its piped output.
- A Deploy pull request's commit was built with git plumbing and a
  throwaway index, and pushed with a URL-keyed auth header in git's
  environment. GitHub calls went through hand-written REST and GraphQL
  requests.
- `check` read each pinned release's tasks from `git ls-tree`, following
  mise's rules for config files and task directories by hand.
- An argparse parser repeated the commands the `//deploy:*` tasks
  describe, and `setup`, which runs only locally and handles private keys,
  shared a file with the commands CI runs.

## Decision

- `run` runs a task that needs secrets as
  `fnox -c <file> -P <profile> exec --redact -- mise run //<root>:<task>`,
  with only that file in play, `--if-missing error`, and no global config.
  A task with no secrets in its profile runs without fnox, as before.
- `open` and `promote` commit the pin in a temporary worktree of `main`
  and force-push it with gh as git's only credential helper, then use
  `gh pr list`, `gh pr create` or `gh pr edit`, and `gh pr merge --auto
  --squash` or `--disable-auto`. Tag fetches use the same helper.
- `check` adds a temporary worktree of each pinned release's tag and asks
  mise for its tasks (`mise tasks ls --all --json`), trusting that
  worktree's configs for the call.
- `comment` and `issue` call `gh api` and `gh issue`.
- A secrets file is checked against one declared shape, plus the rules
  that cross fields.
- Each command's arguments are declared once, in its task's `usage`.
  `setup` moves to `deploy/setup.py`.

## Consequences

- `deploy.py` is under 700 lines, and its tests no longer test
  reimplementations of the tools.
- A secret printed by a task shows as `[REDACTED]`, not `***`. A value
  under 3 characters isn't redacted, and a multi-line secret isn't
  redacted line by line, only where the whole value is printed. No current
  secret is either.
- When a key can't decrypt the secrets file, a job shows fnox's own error;
  the fix, rerunning setup with `--new-keys`, is in
  [CONTRIBUTING](../CONTRIBUTING.md#deployments) rather than the message.
- `check` reads tasks exactly as mise finds them, including any rule mise
  adds later, at the cost of a checkout of each pinned release.
- A mise upgrade that can't parse an old release's config makes `check`
  fail for that pin, until it's pinned to a newer release.
- A secrets file's problems are named by their dotted key, such as
  `profiles.deploy.providers.age.type`.

## Links

- [#278](https://github.com/CallumKerson/monorepo-ci-lab/issues/278): use
  fnox, gh, worktrees and mise instead of reimplementing them
- [#277](https://github.com/CallumKerson/monorepo-ci-lab/issues/277): the
  `gh()` helper and fake `gh` this builds on
